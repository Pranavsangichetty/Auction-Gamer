/**
 * Final results of a completed auction (Phase 9B), from GET /auctions/{id}/final-results.
 *
 * Types mirror backend/app/auctions/final_results.py exactly. Everything below is pure so it
 * can be unit tested with Node's built-in runner. The server decides every outcome and every
 * validation status; nothing here recalculates prices or judges a rule.
 */

export type PlayerOutcome = "SOLD" | "UNSOLD" | "WITHDRAWN" | "NOT_PRESENTED";
export type CheckStatus = "PASS" | "FAIL" | "UNAVAILABLE";

export interface FinalSummary {
  auction_id: string;
  name: string;
  season_year: number;
  room_mode: "SOLO" | "HYBRID" | "MULTIPLAYER" | null;
  rule_mode: "HISTORICAL" | "SIMULATION";
  ruleset_code: string;
  ruleset_version: number;
  ruleset_verification: string;
  assumption_preset: string | null;
  simulation_assumptions: string[];
  unverified_rules: string[];
  result_type: "SIMULATED";
  status: "COMPLETED";
  completed_at: string | null;
  players_in_pool: number;
  players_presented: number;
  players_sold: number;
  players_unsold: number;
  players_withdrawn: number;
  players_not_presented: number;
  total_expenditure_paise: number;
  all_squads_valid: boolean;
}

export interface SquadPlayer {
  player_id: string;
  player_name: string;
  role: string | null;
  country: string | null;
  is_overseas: boolean;
  source: "CARRY_OVER" | "AUCTION";
  price_paise: number | null;
}

export interface ValidationCheck {
  rule: string;
  status: CheckStatus;
  detail: string;
  rule_status: string | null;
}

export interface SquadValidation {
  status: "VALID" | "INVALID";
  violations: string[];
  unavailable_rules: string[];
  checks: ValidationCheck[];
  observations: string[];
}

export interface FinalFranchise {
  franchise_code: string;
  franchise_name: string;
  controller: { participant_type: "HUMAN" | "AI"; display_name: string | null };
  starting_purse_paise: number;
  spent_paise: number;
  remaining_purse_paise: number;
  retained_count: number;
  purchased_count: number;
  squad_count: number;
  overseas_count: number;
  role_distribution: Record<string, number>;
  purchased_players: SquadPlayer[];
  squad: SquadPlayer[];
  validation: SquadValidation;
}

export interface FinalPlayer {
  player_id: string;
  player_name: string;
  role: string | null;
  country: string | null;
  is_overseas: boolean | null;
  outcome: PlayerOutcome;
  franchise_code: string | null;
  price_paise: number | null;
  round: number;
  decided_at: string | null;
}

export interface FinalResults {
  summary: FinalSummary;
  integrity: { sales_match_squads: boolean; single_ownership: boolean; unsold_not_in_squads: boolean };
  franchises: FinalFranchise[];
  players: FinalPlayer[];
}

export const OUTCOMES: PlayerOutcome[] = ["SOLD", "UNSOLD", "WITHDRAWN", "NOT_PRESENTED"];

export const OUTCOME_LABEL: Record<PlayerOutcome, string> = {
  SOLD: "Sold",
  UNSOLD: "Unsold",
  WITHDRAWN: "Withdrawn",
  NOT_PRESENTED: "Never presented",
};

export const RULE_LABEL: Record<string, string> = {
  squad_max: "Maximum squad size",
  squad_min: "Minimum squad size",
  overseas_squad_max: "Maximum overseas players",
  purse_conserved: "Purse accounting",
  squad_counts_match: "Squad counts",
  no_duplicate_players: "No duplicate players",
  role_composition: "Role composition",
  overseas_xi_max: "Overseas players in a playing XI",
  purse_reserve_per_open_slot: "Purse reserve per open slot",
  bid_increment_ladder: "Bid increments",
  jump_bids_allowed: "Jump bids",
  unsold_rerun_allowed: "Unsold players return",
  lot_open_seconds: "Lot open time",
  bid_reset_seconds: "Bid clock reset",
};

export const RULE_STATUS_LABEL: Record<string, string> = {
  OFFICIAL: "Official",
  OFFICIAL_DERIVED: "Derived from official data",
  SECONDARY: "Secondary source",
  UNCONFIRMED: "Unconfirmed",
  SIMULATION_ASSUMPTION: "Simulation assumption",
};

export const ruleLabel = (rule: string) => RULE_LABEL[rule] ?? rule.replaceAll("_", " ");

/** The page state for an API outcome. Only a 200 with data is ever shown as final results. */
export type ResultsView =
  | { kind: "loading" }
  | { kind: "ready"; data: FinalResults }
  | { kind: "not_final"; message: string }
  | { kind: "cancelled" }
  | { kind: "not_found" }
  | { kind: "signed_out" }
  | { kind: "empty" }
  | { kind: "error"; message: string };

export function resultsView(
  loading: boolean,
  error: { status: number; code: string; message: string } | null,
  data: FinalResults | null,
): ResultsView {
  if (loading) return { kind: "loading" };
  if (error) {
    if (error.code === "AUCTION_CANCELLED") return { kind: "cancelled" };
    if (error.code === "RESULTS_NOT_FINAL") return { kind: "not_final", message: error.message };
    if (error.status === 401) return { kind: "signed_out" };
    // A non-member gets 403 or 404 from the API; neither reveals whether the auction exists.
    if (error.status === 404 || error.status === 403) return { kind: "not_found" };
    return { kind: "error", message: error.message };
  }
  if (!data || !data.summary || !Array.isArray(data.franchises)) return { kind: "empty" };
  return { kind: "ready", data };
}

/** The viewer's franchise first, then by code. The server already sorts by code. */
export function orderFranchises(franchises: FinalFranchise[], mine: string | null): FinalFranchise[] {
  return [...franchises].sort((a, b) =>
    a.franchise_code === mine ? -1 : b.franchise_code === mine ? 1 : a.franchise_code.localeCompare(b.franchise_code),
  );
}

export function countByOutcome(players: FinalPlayer[]): Record<PlayerOutcome, number> {
  const counts: Record<PlayerOutcome, number> = { SOLD: 0, UNSOLD: 0, WITHDRAWN: 0, NOT_PRESENTED: 0 };
  for (const p of players) counts[p.outcome] += 1;
  return counts;
}

/**
 * Players with one outcome, optionally matching a name search. The backend already returns one
 * final row per player; de-duplicating by id again keeps a re-auctioned player listed once even
 * if a response ever repeated one.
 */
export function playersWith(players: FinalPlayer[], outcome: PlayerOutcome, query = ""): FinalPlayer[] {
  const q = query.trim().toLowerCase();
  const seen = new Set<string>();
  const rows = players.filter((p) => {
    if (p.outcome !== outcome || seen.has(p.player_id)) return false;
    seen.add(p.player_id);
    return !q || p.player_name.toLowerCase().includes(q);
  });
  if (outcome === "SOLD") return rows.sort((a, b) => (b.price_paise ?? 0) - (a.price_paise ?? 0));
  return rows.sort((a, b) => a.player_name.localeCompare(b.player_name));
}

/** Checks grouped so unavailable rules are never shown as passed or failed. */
export function groupChecks(v: SquadValidation): Record<CheckStatus, ValidationCheck[]> {
  const groups: Record<CheckStatus, ValidationCheck[]> = { FAIL: [], PASS: [], UNAVAILABLE: [] };
  for (const c of v.checks) (groups[c.status] ?? groups.UNAVAILABLE).push(c);
  return groups;
}

/** Role counts in a fixed order, then any role the server reported that is not listed. */
export function roleRows(distribution: Record<string, number>): [string, number][] {
  const order = ["BATTER", "WICKETKEEPER", "ALL_ROUNDER", "BOWLER"];
  const known = order.filter((r) => distribution[r]).map((r): [string, number] => [r, distribution[r]]);
  const rest = Object.entries(distribution).filter(([r, n]) => !order.includes(r) && n > 0);
  return [...known, ...rest.sort(([a], [b]) => a.localeCompare(b))];
}

/** Share of the starting purse spent, 0 to 100. A zero purse reads as nothing spent. */
export function spentShare(f: FinalFranchise): number {
  if (f.starting_purse_paise <= 0) return 0;
  return Math.min(100, Math.round((f.spent_paise / f.starting_purse_paise) * 100));
}

export function roomPath(id: string, mode: FinalSummary["room_mode"]): string {
  return `${mode === "SOLO" ? "/solo" : "/rooms"}/${encodeURIComponent(id)}`;
}
