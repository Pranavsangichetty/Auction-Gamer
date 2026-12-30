/** Mirrors backend/app/auctions/snapshot.py and router.py. All money values are integer paise. */

export type AuctionStatus =
  | "CREATED"
  | "CONFIGURING"
  | "READY"
  | "RUNNING"
  | "PLAYER_PRESENTED"
  | "BIDDING_OPEN"
  | "SOLD"
  | "UNSOLD"
  | "PAUSED"
  | "COMPLETED"
  | "CANCELLED";

export interface LotView {
  lot_id: string;
  lot_number: number;
  round: number;
  player_id: string;
  player_name: string;
  country: string | null;
  is_overseas: boolean;
  role: string | null;
  status: "QUEUED" | "PRESENTED" | "BIDDING" | "SOLD" | "UNSOLD" | "WITHDRAWN";
  reserve_price_paise: number;
  current_bid_paise: number | null;
  leading_franchise_code: string | null;
  next_bid_paise: number | null;
  bid_count: number;
  version: number;
  deadline_at: string | null;
}

export interface Balance {
  total_purse_paise: number;
  retained_spend_paise: number;
  starting_purse_paise: number;
  spent_paise: number;
  remaining_purse_paise: number;
  max_affordable_bid_paise: number;
  squad_count: number;
  overseas_count: number;
  retained_count: number;
}

export interface Seat {
  seat: number;
  franchise_code: string;
  franchise_name: string;
  participant_type: "HUMAN" | "AI";
  display_name: string | null;
  is_you: boolean;
  balance: Balance | null;
}

export interface RuleView {
  rule_id: string;
  key: string;
  value: unknown;
  status: string;
  description: string;
  essential: boolean;
  officially_confirmed: boolean;
}

export interface Snapshot {
  server_time: string;
  auction: {
    id: string;
    name: string;
    season_year: number;
    status: AuctionStatus;
    paused_from: AuctionStatus | null;
    mode: "SOLO" | "HYBRID" | "MULTIPLAYER" | null;
    rule_mode: "HISTORICAL" | "SIMULATION";
    assumption_preset: string | null;
    round: number;
    version: number;
    event_sequence: number;
  };
  rules: RuleView[];
  current_lot: LotView | null;
  lots: { total: number; queued?: number; presented?: number; bidding?: number; sold?: number; unsold?: number; withdrawn?: number };
  participants: Seat[];
  you: { is_host: boolean; seat: number | null; franchise_code: string | null };
  join_code?: string;
  readiness?: { name: string; ok: boolean; detail: string }[];
}

export interface AuctionEvent {
  type: "event";
  sequence: number;
  event_type: string;
  payload: Record<string, unknown>;
  occurred_at: string;
}

export interface AiSeat {
  seat: number;
  franchise_code: string;
  participant_type: "HUMAN" | "AI";
  personality: string | null;
  personality_source: "ASSIGNED" | "SEAT_DEFAULT" | null;
}

export interface AiSeats {
  personalities: string[];
  assignable: boolean;
  seats: AiSeat[];
}

export interface AuctionResults {
  season_year: number;
  result_type: "SIMULATED";
  rule_mode: string;
  results: {
    player_id: string;
    player_name: string;
    outcome: "SOLD" | "UNSOLD";
    franchise_code: string | null;
    price_paise: number | null;
    decided_by: string;
    lot_id: string;
  }[];
  franchises: {
    franchise_code: string;
    starting_purse_paise: number;
    spent_paise: number;
    remaining_purse_paise: number;
    squad_count: number;
    overseas_count: number;
    squad: { player_id: string; source: string; price_paise: number | null; is_overseas: boolean }[];
  }[];
}

/** POST /auctions/rooms/lookup: what a code holder sees before joining. No names or balances. */
export interface RoomPreview {
  auction_id: string;
  name: string;
  season_year: number;
  mode: "HYBRID" | "MULTIPLAYER";
  status: AuctionStatus;
  rule_mode: "HISTORICAL" | "SIMULATION";
  joinable: boolean;
  humans: number;
  min_humans: number;
  max_humans: number;
  seats: { franchise_code: string; franchise_name: string; occupied_by: "HUMAN" | "AI" | null }[];
}