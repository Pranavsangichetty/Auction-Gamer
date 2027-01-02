/**
 * CFAI analytics dashboard view logic (Phase 11D). Pure functions, unit tested with npm test.
 *
 * Every figure comes from the analytics API, which reads the CFAI Snowflake views. Nothing here
 * invents or samples data: an empty section stays empty.
 */

export interface AnalyticsAuction {
  auction_id: string;
  name: string | null;
  season_year: number;
  mode: string;
  status: string;
  ended_at: string | null;
  lots: number;
  sold_lots: number;
}

export interface AnalyticsStatus {
  state: "DISABLED" | "MISCONFIGURED" | "CONFIGURED";
  cortex: "CONFIGURED" | "DISABLED";
  questions: { id: string; text: string }[];
}

type Num = number | null;

export interface Kpis {
  AUCTION_MODE: string;
  SEASON_YEAR: number;
  DURATION_SECONDS: Num;
  PARTICIPANTS: number;
  HUMAN_PARTICIPANTS: number;
  LOTS: number;
  SOLD_LOTS: number;
  UNSOLD_LOTS: number;
  WITHDRAWN_LOTS: number;
  LOTS_WITHOUT_RESULT: number;
  TOTAL_SPEND_PAISE: number;
  AVG_SOLD_PRICE_PAISE: Num;
  TOP_SOLD_PRICE_PAISE: Num;
  BIDS: number;
  HUMAN_BIDS: number;
  AI_BIDS: number;
  HUMAN_BID_SHARE: Num;
  CONTESTED_LOTS: number;
  CFAI_DECISIONS: number;
}

export interface FranchiseRow {
  FRANCHISE_CODE: string;
  CONTROLLER_TYPE: string | null;
  TOTAL_PURSE_PAISE: Num;
  RETAINED_SPEND_PAISE: Num;
  STARTING_PURSE_PAISE: Num;
  SPENT_PAISE: Num;
  REMAINING_PURSE_PAISE: Num;
  SQUAD_COUNT: Num;
  OVERSEAS_COUNT: Num;
  AUCTION_BUYS: number;
  AVG_PRICE_PER_BUY_PAISE: Num;
  PREMIUM_OVER_RESERVE_PAISE: Num;
  SPEND_TO_RESERVE_RATIO: Num;
  PURSE_USED_RATIO: Num;
  CONTESTED_BUYS: number;
  SPEND_RECONCILES: boolean | null;
}

export interface SquadRow {
  FRANCHISE_CODE: string;
  PRIMARY_ROLE: string;
  PLAYER_COUNT: number;
  OVERSEAS_COUNT: number;
}

export interface LotRow {
  LOT_NUMBER: number;
  PLAYER_NAME: string | null;
  PRIMARY_ROLE: string | null;
  RESERVE_PRICE_PAISE: Num;
  OUTCOME: string | null;
  BUYER_FRANCHISE_CODE: string | null;
  FINAL_PRICE_PAISE: Num;
  BID_COUNT: number;
  BIDDING_FRANCHISES: number;
  HUMAN_BIDS: number;
  AI_BIDS: number;
  IS_CONTESTED: boolean;
  PRICE_TO_RESERVE_RATIO: Num;
  CFAI_DECISIONS: number;
}

export interface AlignmentRow {
  PROFILE_CODE: string;
  DECISION_ALIGNMENT: string;
  DECISIONS: number;
}

export interface ValuationRow {
  PLAYER_NAME: string | null;
  PROFILE_CODE: string;
  DECISION_FRANCHISE_CODE: string | null;
  ACTION: string;
  PREDICTED_VALUATION_PAISE: Num;
  PREDICTED_MAX_JUSTIFIED_BID_PAISE: Num;
  OBSERVED_FINAL_PRICE_PAISE: Num;
  OBSERVED_WON_LOT: boolean | null;
  PRICE_MINUS_PREDICTED_VALUATION_PAISE: Num;
  PRICE_WITHIN_PREDICTED_MAX: boolean | null;
}

export interface ProfileRow {
  PROFILE_CODE: string;
  FRANCHISES: number;
  DECISIONS: number;
  BID_DECISIONS: number;
  PASS_DECISIONS: number;
  ACCEPTED_BIDS: number;
  LOTS_WON: number;
  SOLD_LOTS_EVALUATED: number;
  AVG_PREDICTED_VALUATION_PAISE: Num;
  VALUATION_ERROR_SAMPLES: number;
  MEAN_ABS_VALUATION_ERROR_PAISE: Num;
}

export interface Dashboard {
  auction_id: string;
  kpis: Kpis | null;
  franchises: FranchiseRow[];
  squads: SquadRow[];
  lots: LotRow[];
  alignment: AlignmentRow[];
  valuations: ValuationRow[];
  profiles: ProfileRow[];
  labels: { observed: string; predicted: string; predicted_fields: string[] };
  sample: { auctions: number; note: string };
}

export interface Insight {
  question_id: string;
  question: string;
  answer: string;
  answer_source: "COMPUTED";
  facts: Record<string, unknown>[];
  narrative: string | null;
  cortex: { state: "DISABLED" | "OK" | "UNAVAILABLE" | "SKIPPED" | "PENDING"; model?: string; reason?: string };
}

export type AnalyticsView =
  | { kind: "loading" }
  | { kind: "ready"; data: Dashboard }
  | { kind: "disabled" }
  | { kind: "unavailable"; message: string }
  | { kind: "not_synced" }
  | { kind: "not_found" }
  | { kind: "signed_out" }
  | { kind: "empty" }
  | { kind: "error"; message: string };

type ErrorLike = { status: number; code: string; message: string } | null;

export function analyticsView(loading: boolean, error: ErrorLike, data: Dashboard | null): AnalyticsView {
  if (loading) return { kind: "loading" };
  if (error) {
    if (error.code === "ANALYTICS_DISABLED") return { kind: "disabled" };
    if (error.code === "ANALYTICS_UNAVAILABLE" || error.code === "ANALYTICS_TIMEOUT")
      return { kind: "unavailable", message: error.message };
    if (error.code === "ANALYTICS_NOT_SYNCED") return { kind: "not_synced" };
    if (error.status === 401) return { kind: "signed_out" };
    if (error.status === 404 || error.status === 403) return { kind: "not_found" };
    return { kind: "error", message: error.message };
  }
  if (!data || !data.kpis || !Array.isArray(data.franchises)) return { kind: "empty" };
  return { kind: "ready", data };
}

/** Share of a total as a whole percentage, or null when the total is zero or unknown. */
export function pct(part: Num, total: Num): number | null {
  if (part === null || total === null || total <= 0) return null;
  return Math.round((part / total) * 1000) / 10;
}

/** Bar width in percent of the largest value, clamped to 0..100. */
export function barWidth(value: Num, max: number): number {
  if (value === null || max <= 0) return 0;
  return Math.max(0, Math.min(100, (value / max) * 100));
}

export type FranchiseSort = "spent" | "remaining" | "squad" | "code";

export function sortFranchises(rows: FranchiseRow[], by: FranchiseSort): FranchiseRow[] {
  const key = (r: FranchiseRow): number =>
    by === "spent" ? (r.SPENT_PAISE ?? -1) : by === "remaining" ? (r.REMAINING_PURSE_PAISE ?? -1) : (r.SQUAD_COUNT ?? -1);
  return [...rows].sort((a, b) =>
    by === "code" ? a.FRANCHISE_CODE.localeCompare(b.FRANCHISE_CODE) : key(b) - key(a) || a.FRANCHISE_CODE.localeCompare(b.FRANCHISE_CODE),
  );
}

/** Rupees from paise as crore or lakh with at most two decimals, keeping the sign. */
export function money(paise: Num, signed = false): string {
  if (paise === null || !Number.isFinite(paise)) return "n/a";
  const sign = paise < 0 ? "-" : signed && paise > 0 ? "+" : "";
  const rupees = Math.abs(paise) / 100;
  const fmt = (v: number) => v.toLocaleString("en-IN", { maximumFractionDigits: 2 });
  if (rupees >= 1e7) return `${sign}₹${fmt(rupees / 1e7)} Cr`;
  if (rupees >= 1e5) return `${sign}₹${fmt(rupees / 1e5)} L`;
  return `${sign}₹${fmt(rupees)}`;
}

export const ROLE_ORDER = ["BATTER", "WICKETKEEPER", "ALL_ROUNDER", "BOWLER", "UNKNOWN"];

/** Roles present in the data, in display order, with per franchise counts. */
export function roleMatrix(squads: SquadRow[]): { roles: string[]; rows: { code: string; counts: Record<string, number>; total: number }[] } {
  const present = new Set(squads.map((s) => s.PRIMARY_ROLE));
  const roles = [...ROLE_ORDER.filter((r) => present.has(r)), ...[...present].filter((r) => !ROLE_ORDER.includes(r)).sort()];
  const by = new Map<string, Record<string, number>>();
  for (const s of squads) {
    const counts = by.get(s.FRANCHISE_CODE) ?? {};
    counts[s.PRIMARY_ROLE] = (counts[s.PRIMARY_ROLE] ?? 0) + s.PLAYER_COUNT;
    by.set(s.FRANCHISE_CODE, counts);
  }
  const rows = [...by.entries()]
    .map(([code, counts]) => ({ code, counts, total: Object.values(counts).reduce((a, b) => a + b, 0) }))
    .sort((a, b) => a.code.localeCompare(b.code));
  return { roles, rows };
}

export const ALIGNMENT_LABEL: Record<string, string> = {
  BID_AND_WON: "Bid and won",
  BID_SOLD_ELSEWHERE: "Bid, sold to another team",
  BID_NOT_SOLD: "Bid, lot not sold",
  PASSED_BUT_WON: "Passed while leading, won",
  PASSED_SOLD_ELSEWHERE: "Passed, sold to another team",
  PASSED_NOT_SOLD: "Passed, lot not sold",
  NO_RESULT: "No result yet",
  OTHER: "Other",
};

export function alignmentTotals(rows: AlignmentRow[], profile: string | null): { key: string; decisions: number }[] {
  const totals = new Map<string, number>();
  for (const r of rows) {
    if (profile && r.PROFILE_CODE !== profile) continue;
    totals.set(r.DECISION_ALIGNMENT, (totals.get(r.DECISION_ALIGNMENT) ?? 0) + r.DECISIONS);
  }
  const order = Object.keys(ALIGNMENT_LABEL);
  return [...totals.entries()]
    .map(([key, decisions]) => ({ key, decisions }))
    .sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
}

export function profileLabel(code: string): string {
  return code
    .toLowerCase()
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}
