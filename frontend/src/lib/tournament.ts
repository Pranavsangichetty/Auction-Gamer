/**
 * Tournaments built from completed auctions (Phase 9C), from GET /tournaments/{id}.
 *
 * Types mirror backend/app/tournaments/service.py `detail`. The server decides every
 * transition, result and table position; the helpers here only shape data for display.
 */

export type TournamentStatus = "DRAFT" | "READY" | "IN_PROGRESS" | "COMPLETED" | "CANCELLED";
export type FixtureStatus = "SCHEDULED" | "COMPLETED" | "NO_RESULT" | "CANCELLED";

export interface ScoringPolicy {
  code: string;
  status: string;
  win: number;
  no_result: number;
  loss: number;
  ranking: string[];
  net_run_rate: string;
}

export interface Score {
  home_runs: number;
  home_balls: number;
  away_runs: number;
  away_balls: number;
}

export interface Fixture {
  id: string;
  fixture_number: number;
  round: number;
  home_code: string;
  away_code: string;
  status: FixtureStatus;
  scheduled_at: string | null;
  winner_code: string | null;
  score: Score | null;
  result_summary: string | null;
  recorded_at: string | null;
}

export interface StandingRow {
  position: number;
  franchise_code: string;
  played: number;
  won: number;
  lost: number;
  no_result: number;
  points: number;
  net_run_rate: number | null;
}

export interface TournamentFranchise {
  franchise_code: string;
  controller_type: "HUMAN" | "AI";
  controller_name: string | null;
  squad_count: number;
  overseas_count: number;
  snapshot_sha256: string;
  squad_snapshot: { franchise_name: string; spent_paise: number; remaining_purse_paise: number; validation_status: string };
}

export interface TournamentDetail {
  tournament: {
    id: string;
    auction_id: string;
    name: string;
    season_year: number;
    room_mode: "SOLO" | "HYBRID" | "MULTIPLAYER" | null;
    status: TournamentStatus;
    format: string;
    schedule_type: "GENERATED";
    scoring_policy: ScoringPolicy;
    created_at: string;
    ready_at: string | null;
    started_at: string | null;
    ended_at: string | null;
    is_host: boolean;
    your_franchise_code: string | null;
    fixture_counts: Record<FixtureStatus, number>;
  };
  franchises: TournamentFranchise[];
  fixtures: Fixture[];
  standings: StandingRow[];
}

export const STATUS_LABEL: Record<TournamentStatus, string> = {
  DRAFT: "Draft",
  READY: "Ready",
  IN_PROGRESS: "In progress",
  COMPLETED: "Completed",
  CANCELLED: "Cancelled",
};

export const FIXTURE_LABEL: Record<FixtureStatus, string> = {
  SCHEDULED: "Scheduled",
  COMPLETED: "Result",
  NO_RESULT: "No result",
  CANCELLED: "Cancelled",
};

/** The host actions the server allows from each status. The server re-checks every one. */
export function hostActions(status: TournamentStatus, pending: number): ("ready" | "start" | "complete" | "cancel")[] {
  if (status === "DRAFT") return ["ready", "cancel"];
  if (status === "READY") return ["start", "cancel"];
  if (status === "IN_PROGRESS") return pending === 0 ? ["complete", "cancel"] : ["cancel"];
  return [];
}

/** Balls as cricket overs: 117 -> "19.3". */
export function overs(balls: number): string {
  return `${Math.floor(balls / 6)}${balls % 6 ? `.${balls % 6}` : ""}`;
}

/** One line describing a fixture's outcome. Nothing is shown that was not recorded. */
export function fixtureLine(f: Fixture): string {
  if (f.status === "SCHEDULED") return "Not played yet";
  if (f.status === "CANCELLED") return "Cancelled";
  const score = f.score
    ? ` · ${f.home_code} ${f.score.home_runs} (${overs(f.score.home_balls)}) v ${f.away_code} ${f.score.away_runs} (${overs(f.score.away_balls)})`
    : "";
  if (f.status === "NO_RESULT") return `No result${score}`;
  return `${f.winner_code} won${score}`;
}

export function formatNrr(nrr: number | null): string {
  if (nrr === null) return "—";
  return `${nrr > 0 ? "+" : ""}${nrr.toFixed(3)}`;
}

export function roundsOf(fixtures: Fixture[]): [number, Fixture[]][] {
  const map = new Map<number, Fixture[]>();
  for (const f of fixtures) map.set(f.round, [...(map.get(f.round) ?? []), f]);
  return [...map.entries()].sort(([a], [b]) => a - b);
}

/** Fixtures one franchise plays, or all of them. */
export function fixturesFor(fixtures: Fixture[], code: string | null): Fixture[] {
  return code ? fixtures.filter((f) => f.home_code === code || f.away_code === code) : fixtures;
}
