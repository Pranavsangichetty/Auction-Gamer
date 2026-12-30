/**
 * Unit tests for the final results view logic (Phase 9B): npm test
 */
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  countByOutcome,
  groupChecks,
  orderFranchises,
  playersWith,
  resultsView,
  roleRows,
  roomPath,
  ruleLabel,
  spentShare,
} from "./results.ts";
import type { FinalFranchise, FinalPlayer, FinalResults, SquadValidation } from "./results.ts";

function player(over: Partial<FinalPlayer> = {}): FinalPlayer {
  return {
    player_id: "p1", player_name: "A Player", role: "BATTER", country: "India", is_overseas: false,
    outcome: "SOLD", franchise_code: "CSK", price_paise: 300_000_000, round: 1, decided_at: "2026-12-30T00:00:00Z",
    ...over,
  }; // prettier-ignore
}

const VALID: SquadValidation = {
  status: "VALID",
  violations: [],
  unavailable_rules: ["role_composition"],
  checks: [
    { rule: "squad_max", status: "PASS", detail: "20 players, rule requires at most 25", rule_status: "OFFICIAL" },
    { rule: "squad_min", status: "FAIL", detail: "12 players, rule requires at least 18", rule_status: "SIMULATION_ASSUMPTION" },
    { rule: "role_composition", status: "UNAVAILABLE", detail: "No role composition rule is recorded", rule_status: null },
  ],
  observations: ["No wicketkeeper in the squad"],
};

function franchise(code: string, over: Partial<FinalFranchise> = {}): FinalFranchise {
  return {
    franchise_code: code, franchise_name: `${code} name`, controller: { participant_type: "AI", display_name: null },
    starting_purse_paise: 1_000_000_000, spent_paise: 250_000_000, remaining_purse_paise: 750_000_000,
    retained_count: 10, purchased_count: 1, squad_count: 11, overseas_count: 2,
    role_distribution: { BATTER: 5, BOWLER: 6 }, purchased_players: [], squad: [], validation: VALID, ...over,
  }; // prettier-ignore
}

const DATA = {
  summary: { auction_id: "a1" },
  integrity: { sales_match_squads: true, single_ownership: true, unsold_not_in_squads: true },
  franchises: [franchise("CSK")],
  players: [],
} as unknown as FinalResults;

describe("resultsView", () => {
  it("shows loading first", () => {
    assert.equal(resultsView(true, null, null).kind, "loading");
  });
  it("shows final results only for a successful response with data", () => {
    assert.deepEqual(resultsView(false, null, DATA), { kind: "ready", data: DATA });
  });
  it("never shows a dashboard for an unfinished auction", () => {
    const v = resultsView(false, { status: 409, code: "RESULTS_NOT_FINAL", message: "now RUNNING" }, null);
    assert.deepEqual(v, { kind: "not_final", message: "now RUNNING" });
  });
  it("never shows a dashboard for a cancelled auction", () => {
    assert.equal(resultsView(false, { status: 409, code: "AUCTION_CANCELLED", message: "x" }, null).kind, "cancelled");
  });
  it("treats 404 and 403 alike so membership is not revealed", () => {
    assert.equal(resultsView(false, { status: 404, code: "NOT_FOUND", message: "x" }, null).kind, "not_found");
    assert.equal(resultsView(false, { status: 403, code: "FORBIDDEN", message: "x" }, null).kind, "not_found");
  });
  it("reports an expired session", () => {
    assert.equal(resultsView(false, { status: 401, code: "UNAUTHENTICATED", message: "x" }, null).kind, "signed_out");
  });
  it("passes other errors through", () => {
    assert.deepEqual(resultsView(false, { status: 0, code: "NETWORK_ERROR", message: "offline" }, null), { kind: "error", message: "offline" });
  });
  it("reports empty or malformed data instead of rendering it", () => {
    assert.equal(resultsView(false, null, null).kind, "empty");
    assert.equal(resultsView(false, null, { summary: null } as unknown as FinalResults).kind, "empty");
  });
});

describe("player outcomes", () => {
  const players = [
    player({ player_id: "a", player_name: "Zed", price_paise: 100 }),
    player({ player_id: "b", player_name: "Amy", price_paise: 900 }),
    player({ player_id: "c", player_name: "Cal", outcome: "UNSOLD", franchise_code: null, price_paise: null }),
    player({ player_id: "d", player_name: "Bo", outcome: "WITHDRAWN", franchise_code: null, price_paise: null }),
    player({ player_id: "e", player_name: "Eve", outcome: "NOT_PRESENTED", franchise_code: null, price_paise: null, decided_at: null }),
  ];
  it("counts every category separately", () => {
    assert.deepEqual(countByOutcome(players), { SOLD: 2, UNSOLD: 1, WITHDRAWN: 1, NOT_PRESENTED: 1 });
  });
  it("lists sold players by price with their buyer", () => {
    const sold = playersWith(players, "SOLD");
    assert.deepEqual(sold.map((p) => p.player_id), ["b", "a"]);
    assert.ok(sold.every((p) => p.franchise_code && p.price_paise));
  });
  it("keeps each outcome apart", () => {
    assert.deepEqual(playersWith(players, "UNSOLD").map((p) => p.player_id), ["c"]);
    assert.deepEqual(playersWith(players, "WITHDRAWN").map((p) => p.player_id), ["d"]);
    assert.deepEqual(playersWith(players, "NOT_PRESENTED").map((p) => p.player_id), ["e"]);
  });
  it("lists a re-auctioned player once", () => {
    const twice = [player({ player_id: "r", round: 2 }), player({ player_id: "r", round: 2 })];
    assert.equal(playersWith(twice, "SOLD").length, 1);
  });
  it("filters by name without case", () => {
    assert.deepEqual(playersWith(players, "SOLD", " amy ").map((p) => p.player_id), ["b"]);
  });
});

describe("squad validation", () => {
  it("keeps passed failed and unavailable checks apart", () => {
    const g = groupChecks(VALID);
    assert.deepEqual(g.PASS.map((c) => c.rule), ["squad_max"]);
    assert.deepEqual(g.FAIL.map((c) => c.rule), ["squad_min"]);
    assert.deepEqual(g.UNAVAILABLE.map((c) => c.rule), ["role_composition"]);
  });
  it("labels known rules and falls back for unknown ones", () => {
    assert.equal(ruleLabel("overseas_squad_max"), "Maximum overseas players");
    assert.equal(ruleLabel("new_rule"), "new rule");
  });
});

describe("franchises", () => {
  it("puts the viewer's franchise first then sorts by code", () => {
    const order = orderFranchises([franchise("RR"), franchise("CSK"), franchise("MI")], "MI");
    assert.deepEqual(order.map((f) => f.franchise_code), ["MI", "CSK", "RR"]);
  });
  it("sorts by code when the viewer has no franchise", () => {
    assert.deepEqual(orderFranchises([franchise("RR"), franchise("CSK")], null).map((f) => f.franchise_code), ["CSK", "RR"]);
  });
  it("orders roles and keeps roles the server reported as unknown", () => {
    assert.deepEqual(roleRows({ BOWLER: 3, UNKNOWN: 1, BATTER: 2, ALL_ROUNDER: 0 }), [["BATTER", 2], ["BOWLER", 3], ["UNKNOWN", 1]]);
  });
  it("computes purse share safely", () => {
    assert.equal(spentShare(franchise("CSK")), 25);
    assert.equal(spentShare(franchise("CSK", { starting_purse_paise: 0 })), 0);
  });
  it("links back to the right room for each mode", () => {
    assert.equal(roomPath("a1", "SOLO"), "/solo/a1");
    assert.equal(roomPath("a1", "HYBRID"), "/rooms/a1");
    assert.equal(roomPath("a1", "MULTIPLAYER"), "/rooms/a1");
  });
});
