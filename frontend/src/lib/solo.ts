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
  /** Bid history merged from stored bids and live events, oldest first, de-duplicated by key. */
  feed: FeedItem[];
}

export interface FeedItem {
  /** Stable identity: bid:<lot>:<bid sequence> or result:<lot>. Stored and live copies match. */
  key: string;
  kind: "bid" | "sold" | "unsold" | "info";
  text: string;
  player_name: string | null;
  franchise_code: string | null;
  amount_paise: number | null;
  participant_type: string | null;
  at: string;
}

/** One stored bid as returned by GET /auctions/{id}/bids. */
export interface StoredBid {
  id: string;
  lot_id: string;
  player_name: string;
  franchise_code: string;
  participant_type: string;
  amount_paise: number;
  sequence: number;
  created_at: string;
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
const FEED_LIMIT = 500;

// Events whose payload is the full current lot, so the lot can be updated in place.
const LOT_EVENTS = new Set(["bid.accepted", "bidding.opened", "lot.presented"]);

function byTime(a: FeedItem, b: FeedItem): number {
  const t = Date.parse(a.at) - Date.parse(b.at);
  return t !== 0 ? t : a.key < b.key ? -1 : a.key > b.key ? 1 : 0;
}

/** Merge items into the feed: one entry per key, oldest first, bounded. */
export function mergeFeed(feed: FeedItem[], items: FeedItem[]): FeedItem[] {
  const byKey = new Map(feed.map((f) => [f.key, f]));
  for (const item of items) if (!byKey.has(item.key)) byKey.set(item.key, item);
  return [...byKey.values()].sort(byTime).slice(-FEED_LIMIT);
}

export function storedBidItem(b: StoredBid): FeedItem {
  return {
    key: `bid:${b.lot_id}:${b.sequence}`,
    kind: "bid",
    text: `${b.franchise_code} bid for ${b.player_name}`,
    player_name: b.player_name,
    franchise_code: b.franchise_code,
    amount_paise: b.amount_paise,
    participant_type: b.participant_type,
    at: b.created_at,
  };
}

/** Add stored bid history (for example after entering, refreshing or reconnecting). */
export function withHistory(state: LiveState, bids: StoredBid[]): LiveState {
  return { ...state, feed: mergeFeed(state.feed, bids.map(storedBidItem)) };
}

/** One stored lot result as returned by GET /auctions/{id}/results. */
export interface StoredResult {
  lot_id: string;
  player_name: string;
  outcome: "SOLD" | "UNSOLD" | "WITHDRAWN";
  franchise_code: string | null;
  price_paise: number | null;
  decided_at?: string;
}

/** Same key and wording as the live lot.sold, lot.unsold and lot.withdrawn events. */
export function storedResultItem(r: StoredResult): FeedItem | null {
  if (!r.decided_at) return null; // older API without a timestamp: cannot be ordered
  const kind = r.outcome === "SOLD" ? "sold" : r.outcome === "UNSOLD" ? "unsold" : "info";
  return {
    key: `result:${r.lot_id}:lot.${r.outcome.toLowerCase()}`,
    kind,
    text:
      kind === "sold"
        ? `${r.player_name} sold to ${r.franchise_code ?? "a franchise"}`
        : kind === "unsold"
          ? `${r.player_name} went unsold`
          : `${r.player_name} was withdrawn`,
    player_name: r.player_name,
    franchise_code: kind === "sold" ? r.franchise_code : null,
    amount_paise: kind === "sold" ? r.price_paise : null,
    participant_type: null,
    at: r.decided_at,
  };
}

/** Add stored results so SOLD and UNSOLD entries survive a refresh or reconnect. */
export function withResults(state: LiveState, results: StoredResult[]): LiveState {
  const items = results.map(storedResultItem).filter((i): i is FeedItem => i !== null);
  return { ...state, feed: mergeFeed(state.feed, items) };
}

function feedItem(e: AuctionEvent): FeedItem | null {
  const p = e.payload;
  const code = typeof p.franchise_code === "string" ? p.franchise_code : null;
  const name = typeof p.player_name === "string" ? p.player_name : null;
  const lot = typeof p.lot_id === "string" ? p.lot_id : `seq${e.sequence}`;
  if (e.event_type === "bid.accepted") {
    const seq = typeof p.bid_sequence === "number" ? p.bid_sequence : e.sequence;
    return {
      key: `bid:${lot}:${seq}`,
      kind: "bid",
      text: `${code ?? "A franchise"} bid for ${name ?? "this player"}`,
      player_name: name,
      franchise_code: code,
      amount_paise: typeof p.amount_paise === "number" ? p.amount_paise : null,
      participant_type: typeof p.participant_type === "string" ? p.participant_type : null,
      at: e.occurred_at,
    };
  }
  if (e.event_type === "lot.sold" || e.event_type === "lot.unsold" || e.event_type === "lot.withdrawn") {
    const kind = e.event_type === "lot.sold" ? "sold" : e.event_type === "lot.unsold" ? "unsold" : "info";
    const who = name ?? "The player";
    return {
      key: `result:${lot}:${e.event_type}`,
      kind,
      text:
        kind === "sold" ? `${who} sold to ${code ?? "a franchise"}` : kind === "unsold" ? `${who} went unsold` : `${who} was withdrawn`,
      player_name: name,
      franchise_code: kind === "sold" ? code : null,
      amount_paise: kind === "sold" && typeof p.price_paise === "number" ? p.price_paise : null,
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
  const feed = item ? mergeFeed(state.feed, [item]) : state.feed;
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
  /** Withdraw the current player: only while presented or open with no bids yet. */
  withdraw: boolean;
  /** Cancel the whole auction: any non-final state. Completed sales are kept. */
  cancel: boolean;
}

const NONE: Controls = {
  lock: false, start: false, present: false, open: false,
  pause: false, resume: false, nextRound: false, complete: false,
  withdraw: false, cancel: false,
}; // prettier-ignore

/** Host controls the lifecycle allows right now. The server re-checks every one of them. */
export function hostControls(s: Snapshot): Controls {
  if (!s.you.is_host) return NONE;
  const st = s.auction.status;
  const queued = s.lots.queued ?? 0;
  const lot = s.current_lot;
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
    withdraw:
      !!lot &&
      ((st === "PLAYER_PRESENTED" && lot.status === "PRESENTED") ||
        (st === "BIDDING_OPEN" && lot.status === "BIDDING" && lot.bid_count === 0)),
    cancel: st !== "COMPLETED" && st !== "CANCELLED",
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

// Server rejection codes from backend/app/auctions/bidding.py, explained for players.
const REJECTION_TEXT: Record<string, string> = {
  STALE_STATE: "Another franchise bid first. The price has moved; check the new amount and bid again",
  BID_NOT_NEXT_INCREMENT: "That amount is no longer the next legal bid; check the new amount and bid again",
  BID_NOT_HIGHER: "Your bid was not above the current highest bid",
  BID_BELOW_INCREMENT: "Your bid was below the next legal increment",
  ALREADY_LEADING: "You already hold the highest bid",
  BIDDING_CLOSED: "The server clock had already closed this player",
  LOT_NOT_OPEN: "This player is not open for bidding",
  AUCTION_NOT_ACCEPTING_BIDS: "The auction is not accepting bids right now",
  INSUFFICIENT_PURSE: "Your purse cannot cover this bid while keeping the required reserve",
  SQUAD_FULL: "Your squad is at the maximum size",
  OVERSEAS_LIMIT_REACHED: "Your overseas quota is full",
  NOT_PARTICIPANT: "You do not hold a seat in this auction",
  NETWORK_ERROR: "The server could not be reached. Your bid may not have been placed; check the feed",
};

/** A player-facing explanation of a rejected bid; unknown codes fall back to the server text. */
export function explainRejection(code: string, message: string): string {
  return REJECTION_TEXT[code] ?? message;
}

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
