/**
 * Pure Solo auction logic with no React or browser APIs, so it can be unit tested with
 * Node's built-in test runner. The server stays authoritative: nothing here decides whether
 * a bid is legal. It only orders incoming messages and decides what the UI may offer.
 */
import type { AuctionEvent, AuctionStatus, LotView, Snapshot } from "./api/auction-types";

export interface LiveState {
  snapshot: Snapshot | null;
  /** Highest event sequence applied. Events at or below it are duplicates and are ignored. */
  sequence: number;
  /** Accepted bids for the feed, newest first, de-duplicated by sequence. */
  feed: FeedItem[];
}

export interface FeedItem {
  sequence: number;
  kind: "bid" | "sold" | "unsold" | "info";
  text: string;
  franchise_code: string | null;
  amount_paise: number | null;
  participant_type: string | null;
  at: string;
}

export type Incoming =
  | { type: "snapshot"; sequence: number; state: Snapshot }
  | AuctionEvent
  | { type: "pong" };

export interface Applied {
  state: LiveState;
  /** Set when an event left a gap or changed state the event payload cannot describe. */
  resync: "after" | "full" | null;
}

export const EMPTY: LiveState = { snapshot: null, sequence: 0, feed: [] };
const FEED_LIMIT = 40;

// Events whose payload is the full current lot, so the lot can be updated in place.
const LOT_EVENTS = new Set(["bid.accepted", "bidding.opened", "lot.presented"]);

function feedItem(e: AuctionEvent): FeedItem | null {
  const p = e.payload;
  const code = typeof p.franchise_code === "string" ? p.franchise_code : null;
  const name = typeof p.player_name === "string" ? p.player_name : "Player";
  if (e.event_type === "bid.accepted") {
    return {
      sequence: e.sequence,
      kind: "bid",
      text: `${code ?? "A franchise"} bid for ${name}`,
      franchise_code: code,
      amount_paise: typeof p.amount_paise === "number" ? p.amount_paise : null,
      participant_type: typeof p.participant_type === "string" ? p.participant_type : null,
      at: e.occurred_at,
    };
  }
  if (e.event_type === "lot.sold" || e.event_type === "lot.unsold") {
    const sold = e.event_type === "lot.sold";
    return {
      sequence: e.sequence,
      kind: sold ? "sold" : "unsold",
      text: sold ? `${name} sold to ${code ?? "a franchise"}` : `${name} went unsold`,
      franchise_code: sold ? code : null,
      amount_paise: typeof p.price_paise === "number" ? p.price_paise : null,
      participant_type: null,
      at: e.occurred_at,
    };
  }
  return null;
}

/** Apply one server message. Returns the new state and whether a resync is needed. */
export function apply(state: LiveState, msg: Incoming): Applied {
  if (msg.type === "pong") return { state, resync: null };
  if (msg.type === "snapshot") {
    // A snapshot is authoritative and replaces everything, including after a reconnect.
    return { state: { ...state, snapshot: msg.state, sequence: msg.sequence }, resync: null };
  }
  if (msg.sequence <= state.sequence) return { state, resync: null }; // duplicate
  if (state.snapshot === null) return { state, resync: "full" };
  if (msg.sequence !== state.sequence + 1) return { state, resync: "after" }; // gap

  const item = feedItem(msg);
  const feed = item ? [item, ...state.feed].slice(0, FEED_LIMIT) : state.feed;
  const next: LiveState = { ...state, sequence: msg.sequence, feed };
  if (LOT_EVENTS.has(msg.event_type) && typeof msg.payload.lot_id === "string") {
    const lot = msg.payload as unknown as LotView;
    const status: AuctionStatus =
      msg.event_type === "lot.presented" ? "PLAYER_PRESENTED" : "BIDDING_OPEN";
    next.snapshot = {
      ...state.snapshot,
      auction: { ...state.snapshot.auction, status, event_sequence: msg.sequence },
      current_lot: { ...state.snapshot.current_lot, ...lot },
    };
    // Balances and lot counts change on presentation only through status; a full
    // snapshot keeps them exact without trusting partial payloads.
    return { state: next, resync: msg.event_type === "bid.accepted" ? null : "full" };
  }
  // Anything else (sale, unsold, lifecycle, seats) changes data only a snapshot carries.
  return { state: next, resync: "full" };
}

/** Merge a REST state response without going backwards in time. */
export function acceptRest(state: LiveState, snap: Snapshot): LiveState {
  if (state.snapshot && snap.auction.event_sequence < state.sequence) return state;
  return { ...state, snapshot: snap, sequence: snap.auction.event_sequence };
}

// UI permissions ------------------------------------------------------------------------

export interface Controls {
  lock: boolean;
  start: boolean;
  present: boolean;
  open: boolean;
  pause: boolean;
  resume: boolean;
  nextRound: boolean;
  complete: boolean;
}

const NONE: Controls = {
  lock: false, start: false, present: false, open: false,
  pause: false, resume: false, nextRound: false, complete: false,
}; // prettier-ignore

/** Host controls the lifecycle allows right now. The server re-checks every one of them. */
export function hostControls(s: Snapshot): Controls {
  if (!s.you.is_host) return NONE;
  const st = s.auction.status;
  const queued = s.lots.queued ?? 0;
  const between = st === "RUNNING" || st === "SOLD" || st === "UNSOLD";
  return {
    lock: st === "CONFIGURING" && (s.readiness ?? []).every((c) => c.ok),
    start: st === "READY",
    present: between && queued > 0,
    open: st === "PLAYER_PRESENTED",
    pause: ["RUNNING", "PLAYER_PRESENTED", "BIDDING_OPEN", "SOLD", "UNSOLD"].includes(st),
    resume: st === "PAUSED",
    nextRound: between && queued === 0 && (s.lots.unsold ?? 0) > 0,
    complete: between && queued === 0,
  };
}

export type BidBlock =
  | "NOT_SEATED"
  | "NOT_OPEN"
  | "LEADING"
  | "NO_NEXT_BID"
  | "SQUAD_FULL"
  | "OVERSEAS_FULL"
  | "CANNOT_AFFORD"
  | "PASSED";

/**
 * Why the human may not bid right now, or null. Display guidance only, mirroring the server's
 * reasons; the server still validates every bid and its rejection is always shown.
 */
export function bidBlock(s: Snapshot, passedLotId: string | null): BidBlock | null {
  const me = s.participants.find((p) => p.is_you);
  const lot = s.current_lot;
  if (!me || me.participant_type !== "HUMAN") return "NOT_SEATED";
  if (!lot || s.auction.status !== "BIDDING_OPEN" || lot.status !== "BIDDING") return "NOT_OPEN";
  if (passedLotId === lot.lot_id) return "PASSED";
  if (lot.leading_franchise_code === me.franchise_code) return "LEADING";
  if (lot.next_bid_paise === null) return "NO_NEXT_BID";
  const rule = (key: string) => s.rules.find((r) => r.key === key)?.value;
  const b = me.balance;
  if (b) {
    const squadMax = rule("squad_max");
    const overseasMax = rule("overseas_squad_max");
    if (typeof squadMax === "number" && b.squad_count >= squadMax) return "SQUAD_FULL";
    if (lot.is_overseas && typeof overseasMax === "number" && b.overseas_count >= overseasMax)
      return "OVERSEAS_FULL";
    if (lot.next_bid_paise > b.max_affordable_bid_paise) return "CANNOT_AFFORD";
  }
  return null;
}

export const BLOCK_TEXT: Record<BidBlock, string> = {
  NOT_SEATED: "You do not hold a franchise seat in this auction",
  NOT_OPEN: "Bidding is not open for this player",
  LEADING: "You hold the highest bid",
  NO_NEXT_BID: "Bid increments are not configured",
  SQUAD_FULL: "Your squad is full",
  OVERSEAS_FULL: "Your overseas quota is full",
  CANNOT_AFFORD: "The next bid is above what your purse allows",
  PASSED: "You passed on this player",
};

// Seasons -------------------------------------------------------------------------------

export interface SeasonPlayability {
  playable: boolean;
  needsPreset: boolean;
  reason: string;
}

/** A season is offered only when the backend says simulation is possible and rules can be completed. */
export function seasonPlayability(
  season: { simulation_eligible: boolean; historical_eligible: boolean; has_auction: boolean },
  presets: string[],
): SeasonPlayability {
  if (!season.has_auction) return { playable: false, needsPreset: false, reason: "No player pool imported" };
  if (!season.simulation_eligible) return { playable: false, needsPreset: false, reason: "Season data is incomplete" };
  if (season.historical_eligible) return { playable: true, needsPreset: false, reason: "Verified rules" };
  if (presets.length === 0) return { playable: false, needsPreset: false, reason: "Rules are incomplete and no simulation preset exists" };
  return { playable: true, needsPreset: true, reason: "Needs labelled simulation assumptions" };
}
