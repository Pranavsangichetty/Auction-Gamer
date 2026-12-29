/** Mirrors backend/app/catalog/schemas.py. All money values are integer paise. */

export type Verification = "verified" | "unverified" | "conflicting" | "missing";
export type Role = "BATTER" | "BOWLER" | "ALL_ROUNDER" | "WICKETKEEPER";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

/** Mirrors backend/app/seasons/router.py registry entries. */
export type SeasonAvailability = "HISTORICALLY_VERIFIED" | "SIMULATION_ONLY" | "PARTIALLY_CONFIGURED" | "NOT_YET_CONFIGURED";

export interface SeasonEntry {
  year: number;
  name: string;
  status: string;
  auction_format: "MEGA" | "MINI" | "UNKNOWN";
  format_verification: "VERIFIED_OFFICIAL" | "VERIFIED_SECONDARY" | "INFERRED" | "UNVERIFIED";
  format_source_url: string | null;
  data_status: string;
  notes: string | null;
  franchise_count: number;
  has_auction: boolean;
  historical_eligible: boolean;
  simulation_eligible: boolean;
  availability: SeasonAvailability;
}

export interface SourceRef {
  code: string;
  title: string;
  publisher: string;
  url: string;
  published_on: string | null;
  retrieved_at: string;
}

export interface Franchise {
  id: string;
  code: string;
  name: string;
  city: string | null;
  ipl_profile_url: string | null;
  official_website: string | null;
  logo_asset_ref: string | null;
  logo_license_note: string | null;
  is_active: boolean;
  verification_status: Verification;
}

export interface FranchiseSeason {
  franchise: Franchise;
  season_year: number;
  retained_player_count: number;
  retained_overseas_count: number;
  retained_spend_paise: number | null;
  remaining_purse_paise: number | null;
  total_purse_paise: number | null;
  available_slots: number | null;
  available_overseas_slots: number | null;
  post_auction_purse_paise: number | null;
  post_auction_squad_size: number | null;
  post_auction_overseas_count: number | null;
  auction_spend_paise: number;
  players_bought: number;
  verification_status: Verification;
  notes: string | null;
  source: SourceRef;
}

export interface PlayerSummary {
  id: string;
  full_name: string;
  country: string | null;
  is_overseas: boolean | null;
  primary_role: Role | null;
  is_wicketkeeper: boolean | null;
  capped_status: "CAPPED" | "UNCAPPED" | "ASSOCIATE" | null;
  franchise_code: string | null;
  acquisition_type: "RETAINED" | "TRADE" | "AUCTION" | "REPLACEMENT" | null;
  auction_outcome: "SOLD" | "UNSOLD" | "WITHDRAWN" | "NOT_PRESENTED" | null;
  reserve_price_paise: number | null;
  final_price_paise: number | null;
  verification_status: Verification;
}

export interface RosterEntry {
  player: PlayerSummary;
  acquisition_type: string;
  contract_amount_paise: number | null;
  is_overseas: boolean | null;
  effective_from: string;
  verification_status: Verification;
}

export interface Release {
  player_id: string;
  full_name: string;
  is_overseas: boolean | null;
  previous_contract_paise: number | null;
  verification_status: Verification;
}

export interface FranchiseDetail {
  franchise: Franchise;
  seasons: FranchiseSeason[];
  roster: RosterEntry[];
  releases: Release[];
  season_year: number | null;
}

export interface Conflict {
  entity_type: string;
  entity_key: string;
  field: string;
  observed: string[];
  status: "open" | "resolved";
  chosen_value: string | null;
  resolution_note: string;
}

export interface AuctionRecord {
  season_year: number;
  event_code: string;
  auction_type: string;
  list_sr_no: number | null;
  set_code: string | null;
  reserve_price_paise: number;
  capped_status: string | null;
  previous_team_code: string | null;
  outcome: string;
  buyer_franchise_code: string | null;
  final_price_paise: number | null;
  outcome_basis: string;
  verification_status: Verification;
}

export interface PlayerDetail {
  id: string;
  full_name: string;
  first_name: string | null;
  surname: string | null;
  country: string | null;
  is_overseas: boolean | null;
  date_of_birth: string | null;
  batting_style: string | null;
  bowling_style: string | null;
  primary_role: Role | null;
  secondary_role: Role | null;
  is_wicketkeeper: boolean | null;
  state_association: string | null;
  ipl_profile_url: string | null;
  profile_image_url: string | null;
  verification_status: Verification;
  missing_fields: string[];
  auction_records: AuctionRecord[];
  rosters: { season_year: number; franchise_code: string; acquisition_type: string; contract_amount_paise: number | null; effective_from: string; verification_status: Verification }[];
  releases: { season_year: number; franchise_code: string; previous_contract_paise: number | null }[];
  conflicts: Conflict[];
  possible_duplicates: { player_id: string; full_name: string; reason: string; similarity: number; status: string }[];
}

export interface PlayerStats {
  player_id: string;
  items: Record<string, number | string | null>[];
  status: "available" | "missing";
  note: string;
}

export interface Figure {
  scope: string;
  metric: string;
  value: number;
  unit: "count" | "paise";
  source_code: string;
  source_text: string | null;
}

export interface AuctionOverview {
  season_year: number;
  event_code: string;
  auction_type: string;
  held_on: string;
  venue: string | null;
  computed: Record<string, number>;
  published: Figure[];
  franchises: FranchiseSeason[];
  top_buys: PlayerSummary[];
  conflicts: Conflict[];
  sources: SourceRef[];
}

export interface AuctionResult {
  player: PlayerSummary;
  list_sr_no: number | null;
  set_code: string | null;
  outcome: string;
  buyer_franchise_code: string | null;
  reserve_price_paise: number;
  final_price_paise: number | null;
  verification_status: Verification;
}
