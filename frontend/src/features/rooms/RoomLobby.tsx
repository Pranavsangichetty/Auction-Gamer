"use client";

// Hybrid and Multiplayer lobby. Everything shown comes from the authoritative snapshot that the
// existing WebSocket keeps current: participant.joined and participant.left events trigger a full
// resync, so new seats appear without polling and reconnects start from a fresh snapshot.

import { useState } from "react";

import { Badge, Loading } from "@/components/data";
import { Alert, Button, Panel } from "@/components/ui";
import { clsx } from "@/components/ui/clsx";
import type { AiSeats, Snapshot } from "@/lib/api/auction-types";
import type { FranchiseSeason } from "@/lib/api/catalog-types";
import { useApi } from "@/lib/api/useApi";
import { MODE_INFO, ROOM_LIMITS, lobbyControls, lobbySeats, seatCounts, shareUrl } from "@/lib/rooms";
import type { LobbySeat, RoomMode } from "@/lib/rooms";

import { CANCEL_CONFIRM, HostPanel, useAction } from "../solo/actions";
import { FranchiseBadge, PERSONALITY_LABEL } from "../solo/franchise";

const STATE_LABEL: Record<LobbySeat["state"], string> = { you: "You", human: "Human", ai: "AI", empty: "Open seat" };

function RoomCode({ code, name }: { code: string; name: string }) {
  const [note, setNote] = useState<string | null>(null);
  const link = typeof window === "undefined" ? "" : shareUrl(window.location.origin, code);
  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setNote("Room code copied");
    } catch {
      setNote("Copy failed. Select the code and copy it manually.");
    }
  }
  async function share() {
    if (navigator.share) {
      try {
        await navigator.share({ title: `Join ${name}`, text: `Join my Auction Gamer room with code ${code}`, url: link });
        return;
      } catch {
        /* cancelled or blocked: fall back to copying the link */
      }
    }
    try {
      await navigator.clipboard.writeText(link);
      setNote("Invite link copied");
    } catch {
      setNote("Sharing is not available here. Copy the code instead.");
    }
  }
  return (
    <div className="rounded-2xl border border-gold-400/40 bg-gold-400/10 p-4">
      <p className="text-[11px] font-semibold uppercase tracking-[0.25em] text-gold-300">Room code</p>
      <p data-room-code={code} className="mt-1 select-all font-display text-4xl tracking-[0.25em] text-white">
        {code}
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="ghost" onClick={copy}>
          Copy code
        </Button>
        <Button variant="ghost" onClick={share}>
          Share invite
        </Button>
      </div>
      <p role="status" aria-live="polite" className="mt-2 min-h-5 text-xs text-white/60">
        {note}
      </p>
    </div>
  );
}

function SeatCard({ seat, personality, mode }: { seat: LobbySeat; personality?: string | null; mode: RoomMode }) {
  const label = STATE_LABEL[seat.state];
  return (
    <li
      data-seat={seat.franchise_code}
      data-seat-state={seat.state}
      className={clsx(
        "flex min-w-0 items-center gap-3 rounded-2xl border p-3",
        seat.state === "you" && "border-gold-400 bg-gold-400/10",
        seat.state === "human" && "border-sky-400/50 bg-sky-400/5",
        seat.state === "ai" && "border-white/10 bg-arena-950/60",
        seat.state === "empty" && "border-dashed border-white/20 bg-transparent",
      )}
    >
      <span className={clsx("shrink-0", seat.state === "empty" && "opacity-50")}>
        <FranchiseBadge code={seat.franchise_code} />
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate font-semibold">{seat.franchise_name}</p>
        <p className="truncate text-xs text-white/60">
          {seat.state === "you" || seat.state === "human"
            ? `${seat.state === "you" ? "You" : "Human"}${seat.display_name ? ` · ${seat.display_name}` : ""}`
            : seat.state === "ai"
              ? `AI${personality ? ` · ${PERSONALITY_LABEL[personality] ?? personality}` : ""}`
              : mode === "HYBRID"
                ? "Open: a human can claim it, or the AI takes it at lock"
                : "Open: waiting for a human"}
        </p>
      </div>
      <span className="shrink-0">
        <Badge tone={seat.state === "you" ? "gold" : seat.state === "human" ? "sky" : seat.state === "ai" ? "muted" : "ember"}>{label}</Badge>
      </span>
    </li>
  );
}

export function RoomLobby({ snap, base, adopt, offline }: { snap: Snapshot; base: string; adopt: (s: Snapshot) => void; offline: boolean }) {
  const mode = snap.auction.mode as RoomMode;
  const info = MODE_INFO[mode];
  const limits = ROOM_LIMITS[mode];
  const st = snap.auction.status;
  const franchises = useApi<FranchiseSeason[]>(`/seasons/${snap.auction.season_year}/franchises`);
  // Personalities exist only once AI seats do (after a Hybrid lock) and are shown to the host.
  const hasAi = snap.participants.some((p) => p.participant_type === "AI");
  const ai = useApi<AiSeats>(snap.you.is_host && hasAi ? `${base}/ai/seats` : null);
  const personalities = new Map((ai.data?.seats ?? []).map((s) => [s.franchise_code, s.personality]));
  const action = useAction(adopt);
  const controls = lobbyControls(snap);
  const counts = seatCounts(snap.participants);
  const seats = lobbySeats(
    (franchises.data ?? []).map((f) => ({ code: f.franchise.code, name: f.franchise.name })),
    snap.participants,
  );
  const failed = (snap.readiness ?? []).filter((c) => !c.ok);

  return (
    <div className="grid gap-6 lg:grid-cols-[1.6fr_1fr]">
      <Panel>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.3em] text-gold-300">{info.title}</p>
            <h2 className="font-display text-3xl uppercase tracking-wider">The ten franchises</h2>
          </div>
          <dl aria-label="Seat counts" className="flex gap-4 text-center">
            <div>
              <dt className="text-[11px] uppercase tracking-widest text-white/50">Humans</dt>
              <dd data-count="humans" className="font-display text-2xl">
                {counts.humans}
                <span className="text-sm text-white/45">/{limits.max}</span>
              </dd>
            </div>
            <div>
              <dt className="text-[11px] uppercase tracking-widest text-white/50">AI</dt>
              <dd data-count="ai" className="font-display text-2xl">{counts.ai}</dd>
            </div>
            <div>
              <dt className="text-[11px] uppercase tracking-widest text-white/50">Open</dt>
              <dd data-count="empty" className="font-display text-2xl">{counts.empty}</dd>
            </div>
          </dl>
        </div>
        <p role="status" aria-live="polite" className="mt-3 text-sm text-white/70">
          {controls.waiting}
        </p>
        {franchises.loading && <Loading label="Loading franchises" />}
        <ul aria-label="Franchise seats" className="mt-4 grid gap-3 sm:grid-cols-2">
          {seats.map((s) => (
            <SeatCard key={s.franchise_code} seat={s} mode={mode} personality={personalities.get(s.franchise_code)} />
          ))}
        </ul>
      </Panel>

      <div className="space-y-6">
        {snap.join_code && st !== "READY" && <RoomCode code={snap.join_code} name={snap.auction.name} />}
        {!snap.you.is_host && (
          <Panel>
            <h2 className="font-display text-2xl uppercase tracking-wider">You are in</h2>
            <p className="mt-2 text-sm text-white/65">
              The host locks the room and starts the auction. This page switches to the auction automatically.
            </p>
          </Panel>
        )}
        <Panel>
          <h2 className="font-display text-2xl uppercase tracking-wider">Readiness</h2>
          <ul className="mt-3 space-y-2 text-sm">
            {(snap.readiness ?? []).map((c) => (
              <li key={c.name} className="flex gap-2">
                <span aria-hidden className={c.ok ? "text-pitch-400" : "text-ember-500"}>
                  {c.ok ? "✔" : "✖"}
                </span>
                <span>
                  {c.detail}
                  <span className="sr-only">{c.ok ? " (passed)" : " (not yet)"}</span>
                </span>
              </li>
            ))}
            {!snap.readiness && <li className="text-white/60">Seats and rules are locked. Start when ready.</li>}
          </ul>
          {mode === "HYBRID" && st !== "READY" && failed.some((c) => c.name.startsWith("exactly_10")) && (
            <p className="mt-3 text-xs text-white/55">Open seats are expected: the AI fills them when the host locks.</p>
          )}
        </Panel>
        {snap.you.is_host && (
          <HostPanel title="Host controls">
            <div className="mt-4 flex flex-wrap gap-3">
              {st !== "READY" ? (
                <Button
                  disabled={!controls.lock || offline}
                  pending={action.pending === "lock"}
                  onClick={() => action.run("lock", `${base}/lock`)}
                >
                  {mode === "HYBRID" ? "Lock room and fill AI seats" : "Lock room"}
                </Button>
              ) : (
                <Button disabled={!controls.start || offline} pending={action.pending === "start"} onClick={() => action.run("start", `${base}/start`)}>
                  Start auction
                </Button>
              )}
              <Button variant="danger" pending={action.pending === "cancel"} onClick={() => action.run("cancel", `${base}/cancel`, CANCEL_CONFIRM)}>
                Cancel room
              </Button>
            </div>
            {st !== "READY" && controls.lockReason && <p className="mt-3 text-sm text-white/60">{controls.lockReason}</p>}
            {offline && <p className="mt-3 text-sm text-orange-200">Host actions pause until the live connection returns.</p>}
            {action.error && (
              <div className="mt-3">
                <Alert>
                  {action.error.message} <span className="text-white/50">({action.error.code})</span>
                </Alert>
              </div>
            )}
          </HostPanel>
        )}
      </div>
    </div>
  );
}
