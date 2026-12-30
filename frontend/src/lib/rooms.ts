// Pure lobby logic for Solo, Hybrid and Multiplayer rooms. No React or browser APIs, so it is
// unit tested with Node's runner. The server stays authoritative: these helpers only decide
// what the UI offers and explains; every seat and lifecycle rule is enforced by the API.

import type { Seat, Snapshot } from "./api/auction-types";

export type RoomMode = "SOLO" | "HYBRID" | "MULTIPLAYER";

export const SEATS = 10;

/** Mirrors backend ROOM_LIMITS (app/auctions/service.py) for display only. */
export const ROOM_LIMITS: Record<RoomMode, { min: number; max: number }> = {
  SOLO: { min: 1, max: 1 },
  HYBRID: { min: 2, max: 9 },
  MULTIPLAYER: { min: 10, max: 10 },
};

export const MODE_INFO: Record<RoomMode, { title: string; tagline: string; detail: string }> = {
  SOLO: {
    title: "Solo Auction",
    tagline: "You against nine AI franchises",
    detail: "Pick one franchise and start straight away. The other nine are run by the AI with its six personalities.",
  },
  HYBRID: {
    title: "Hybrid Auction",
    tagline: "2 to 9 friends plus AI",
    detail: "Invite friends with a room code. When the host locks the room the AI takes every franchise nobody claimed.",
  },
  MULTIPLAYER: {
    title: "Multiplayer Auction",
    tagline: "Ten humans, no AI",
    detail: "Every franchise is run by a person. The room can only lock once all ten seats are claimed.",
  },
};

/** Room codes are case-insensitive letters and digits, 4 to 16 characters. */
export function normaliseCode(raw: string): string {
  return raw.replace(/\s+/g, "").toUpperCase();
}

export function codeError(raw: string): string | null {
  const code = normaliseCode(raw);
  if (!code) return "Enter the room code you were given";
  if (!/^[A-Z0-9]+$/.test(code)) return "Room codes use letters and numbers only";
  if (code.length < 4 || code.length > 16) return "Room codes are 4 to 16 characters";
  return null;
}

export type SeatState = "you" | "human" | "ai" | "empty";

export interface LobbySeat {
  franchise_code: string;
  franchise_name: string;
  state: SeatState;
  display_name: string | null;
  seat: number | null;
}

/** One entry per franchise of the season, keyed by code, so a seat can never render twice. */
export function lobbySeats(franchises: { code: string; name: string }[], participants: Seat[]): LobbySeat[] {
  const byCode = new Map(participants.map((p) => [p.franchise_code, p]));
  const seen = new Set<string>();
  const out: LobbySeat[] = [];
  for (const f of franchises) {
    if (seen.has(f.code)) continue;
    seen.add(f.code);
    const p = byCode.get(f.code);
    out.push({
      franchise_code: f.code,
      franchise_name: p?.franchise_name ?? f.name,
      state: !p ? "empty" : p.is_you ? "you" : p.participant_type === "AI" ? "ai" : "human",
      display_name: p?.participant_type === "HUMAN" ? p.display_name : null,
      seat: p?.seat ?? null,
    });
  }
  return out;
}

export function seatCounts(participants: Seat[]) {
  const humans = participants.filter((p) => p.participant_type === "HUMAN").length;
  const ai = participants.filter((p) => p.participant_type === "AI").length;
  return { humans, ai, empty: Math.max(0, SEATS - humans - ai) };
}

export interface LobbyControls {
  lock: boolean;
  lockReason: string | null;
  start: boolean;
  startReason: string | null;
  /** Shown to everyone: what the room is waiting for. */
  waiting: string;
}

/** What the host may try next. The API still validates readiness and permissions. */
export function lobbyControls(snap: Snapshot): LobbyControls {
  const mode = (snap.auction.mode ?? "HYBRID") as RoomMode;
  const st = snap.auction.status;
  const { humans, ai } = seatCounts(snap.participants);
  const { min, max } = ROOM_LIMITS[mode];
  const preLock = st === "CREATED" || st === "CONFIGURING";
  let lockReason: string | null = null;
  if (!snap.you.is_host) lockReason = "Only the host can lock the room";
  else if (!preLock) lockReason = st === "READY" ? "The room is already locked" : "The room can no longer change";
  else if (humans < min)
    lockReason =
      mode === "MULTIPLAYER"
        ? `Waiting for ${min - humans} more ${min - humans === 1 ? "human" : "humans"}`
        : `Needs at least ${min} humans (${humans} joined)`;
  else if (mode === "MULTIPLAYER" && ai > 0) lockReason = "Multiplayer rooms cannot contain AI";
  const startReason = !snap.you.is_host ? "Only the host can start the auction" : st !== "READY" ? "Lock the room first" : null;
  const waiting =
    st === "READY"
      ? "Locked. Waiting for the host to start the auction."
      : mode === "MULTIPLAYER"
        ? humans >= max
          ? "All ten seats are claimed. The host can lock the room."
          : `${max - humans} of ${SEATS} seats still open`
        : humans < min
          ? `Waiting for ${min - humans} more ${min - humans === 1 ? "human" : "humans"}`
          : `${humans} humans seated, room for ${max - humans} more. AI fills ${SEATS - humans} seats when the host locks.`;
  return { lock: lockReason === null, lockReason, start: startReason === null, startReason, waiting };
}

export function isRoomMode(mode: string | null | undefined): mode is "HYBRID" | "MULTIPLAYER" {
  return mode === "HYBRID" || mode === "MULTIPLAYER";
}

/** The link a host shares. Only the code travels; joining still needs sign-in and the server's checks. */
export function shareUrl(origin: string, code: string): string {
  return `${origin}/rooms/join?code=${encodeURIComponent(normaliseCode(code))}`;
}
