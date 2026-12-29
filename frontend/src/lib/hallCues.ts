// Turns authoritative auction data into one-off animation cues for the 3D hall. Pure logic so
// it can be unit tested. Cues come only from the de-duplicated feed (accepted bids and server
// results, keyed by server identity) and from lot changes in the snapshot. Rejected bids never
// reach the feed, so they can never cue a paddle. Nothing here changes auction state.

import type { FeedItem } from "./solo";

export type Cue =
  | { type: "bid"; key: string; franchise: string; human: boolean }
  | { type: "sold"; key: string; franchise: string | null }
  | { type: "unsold"; key: string }
  | { type: "present"; key: string };

export interface CueTracker {
  primed: boolean;
  seen: Set<string>;
  lotKey: string | null;
}

export const NEW_TRACKER: CueTracker = { primed: false, seen: new Set(), lotKey: null };

/** Entries older than this on the server clock are history, for example after a reconnect. */
export const FRESH_MS = 8_000;
const SEEN_LIMIT = 2_000;

export interface CueInput {
  feed: FeedItem[];
  status: string;
  lotId: string | null;
  /** Current server time in milliseconds (client clock plus the snapshot offset). */
  serverNow: number;
}

/**
 * Returns the cues to play for new data. The first call primes the tracker: everything already
 * known is history and plays nothing. Each key plays at most once, so replayed or duplicated
 * events and history reloads never repeat an animation.
 */
export function nextCues(tracker: CueTracker, input: CueInput): { tracker: CueTracker; cues: Cue[] } {
  const seen = new Set(tracker.seen);
  const cues: Cue[] = [];
  const presenting = input.lotId && ["PLAYER_PRESENTED", "BIDDING_OPEN"].includes(input.status) ? input.lotId : null;

  for (const item of input.feed) {
    if (seen.has(item.key)) continue;
    seen.add(item.key);
    if (!tracker.primed) continue;
    const age = input.serverNow - Date.parse(item.at);
    if (!(age < FRESH_MS)) continue; // missed while away: the snapshot already shows the outcome
    if (item.kind === "bid" && item.franchise_code) {
      cues.push({ type: "bid", key: item.key, franchise: item.franchise_code, human: item.participant_type === "HUMAN" });
    } else if (item.kind === "sold") {
      cues.push({ type: "sold", key: item.key, franchise: item.franchise_code });
    } else if (item.kind === "unsold") {
      cues.push({ type: "unsold", key: item.key });
    }
  }

  const lotKey = presenting ?? tracker.lotKey;
  if (tracker.primed && presenting && presenting !== tracker.lotKey) cues.push({ type: "present", key: `present:${presenting}` });

  // Bound memory on very long auctions; old keys are far outside the freshness window anyway.
  const trimmed = seen.size > SEEN_LIMIT ? new Set([...seen].slice(-SEEN_LIMIT)) : seen;
  return { tracker: { primed: true, seen: trimmed, lotKey }, cues };
}

export type AuctioneerPose = "idle" | "calling" | "sold" | "unsold";

/** The steady pose follows confirmed auction status only, so missed events cannot leave it wrong. */
export function auctioneerPose(status: string): AuctioneerPose {
  if (status === "SOLD") return "sold";
  if (status === "UNSOLD") return "unsold";
  if (status === "BIDDING_OPEN") return "calling";
  return "idle";
}

/** Rich motion (idle loops, crowd and light effects) is off for reduced motion and by default on small screens. */
export function defaultEffects(reducedMotion: boolean, viewportWidth: number): boolean {
  return !reducedMotion && viewportWidth >= 640;
}
