/**
 * Unit tests for the analytics dashboard view logic (Phase 11D): npm test
 */
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  alignmentTotals,
  analyticsView,
  barWidth,
  money,
  pct,
  profileLabel,
  roleMatrix,
  sortFranchises,
} from "./analytics.ts";
import type { Dashboard, FranchiseRow } from "./analytics.ts";

const err = (status: number, code: string) => ({ status, code, message: `${code} message` });

const dash = (over: Partial<Dashboard> = {}): Dashboard => ({
  auction_id: "a",
  kpis: { LOTS: 3 } as Dashboard["kpis"],
  franchises: [],
  squads: [],
  lots: [],
  alignment: [],
  valuations: [],
  profiles: [],
  labels: { observed: "o", predicted: "p", predicted_fields: [] },
  sample: { auctions: 1, note: "n" },
  ...over,
});

describe("analyticsView", () => {
  it("maps loading, service and access errors to distinct states", () => {
    assert.equal(analyticsView(true, null, null).kind, "loading");
    assert.equal(analyticsView(false, err(503, "ANALYTICS_DISABLED"), null).kind, "disabled");
    assert.equal(analyticsView(false, err(503, "ANALYTICS_UNAVAILABLE"), null).kind, "unavailable");
    assert.equal(analyticsView(false, err(504, "ANALYTICS_TIMEOUT"), null).kind, "unavailable");
    assert.equal(analyticsView(false, err(404, "ANALYTICS_NOT_SYNCED"), null).kind, "not_synced");
    assert.equal(analyticsView(false, err(404, "NOT_FOUND"), null).kind, "not_found");
    assert.equal(analyticsView(false, err(401, "SESSION_REVOKED"), null).kind, "signed_out");
    assert.deepEqual(analyticsView(false, err(500, "BOOM"), null), { kind: "error", message: "BOOM message" });
  });

  it("treats missing KPIs as empty rather than inventing figures", () => {
    assert.equal(analyticsView(false, null, null).kind, "empty");
    assert.equal(analyticsView(false, null, dash({ kpis: null })).kind, "empty");
    assert.equal(analyticsView(false, null, dash()).kind, "ready");
  });
});

describe("numbers", () => {
  it("pct and barWidth handle zero and null safely", () => {
    assert.equal(pct(1, 4), 25);
    assert.equal(pct(1, 3), 33.3);
    assert.equal(pct(null, 4), null);
    assert.equal(pct(1, 0), null);
    assert.equal(barWidth(50, 100), 50);
    assert.equal(barWidth(150, 100), 100);
    assert.equal(barWidth(null, 100), 0);
    assert.equal(barWidth(5, 0), 0);
  });
});

describe("money", () => {
  it("rounds, keeps the sign and handles null", () => {
    assert.equal(money(2_447_368_421), "₹2.45 Cr");
    assert.equal(money(244_736_842), "₹24.47 L");
    assert.equal(money(2_447_368), "₹24,473.68");
    assert.equal(money(-100_000_000), "-₹10 L");
    assert.equal(money(5_000_000, true), "+₹50,000");
    assert.equal(money(0), "₹0");
    assert.equal(money(null), "n/a");
  });
});

describe("sortFranchises", () => {
  const f = (code: string, spent: number | null, remaining: number): FranchiseRow =>
    ({ FRANCHISE_CODE: code, SPENT_PAISE: spent, REMAINING_PURSE_PAISE: remaining, SQUAD_COUNT: 1 }) as FranchiseRow;
  const rows = [f("MI", 0, 900), f("CSK", 300, 500), f("RR", null, 700)];

  it("orders by spend, remaining purse or code and does not mutate input", () => {
    assert.deepEqual(sortFranchises(rows, "spent").map((r) => r.FRANCHISE_CODE), ["CSK", "MI", "RR"]);
    assert.deepEqual(sortFranchises(rows, "remaining").map((r) => r.FRANCHISE_CODE), ["MI", "RR", "CSK"]);
    assert.deepEqual(sortFranchises(rows, "code").map((r) => r.FRANCHISE_CODE), ["CSK", "MI", "RR"]);
    assert.equal(rows[0].FRANCHISE_CODE, "MI");
  });
});

describe("roleMatrix", () => {
  it("keeps display order, sums duplicates and reports unknown roles last", () => {
    const m = roleMatrix([
      { FRANCHISE_CODE: "MI", PRIMARY_ROLE: "BOWLER", PLAYER_COUNT: 2, OVERSEAS_COUNT: 0 },
      { FRANCHISE_CODE: "CSK", PRIMARY_ROLE: "UNKNOWN", PLAYER_COUNT: 1, OVERSEAS_COUNT: 0 },
      { FRANCHISE_CODE: "CSK", PRIMARY_ROLE: "BATTER", PLAYER_COUNT: 3, OVERSEAS_COUNT: 1 },
      { FRANCHISE_CODE: "CSK", PRIMARY_ROLE: "BATTER", PLAYER_COUNT: 1, OVERSEAS_COUNT: 0 },
    ]);
    assert.deepEqual(m.roles, ["BATTER", "BOWLER", "UNKNOWN"]);
    assert.deepEqual(m.rows[0], { code: "CSK", counts: { UNKNOWN: 1, BATTER: 4 }, total: 5 });
    assert.equal(m.rows[1].total, 2);
  });

  it("is empty for no squads", () => {
    assert.deepEqual(roleMatrix([]), { roles: [], rows: [] });
  });
});

describe("alignmentTotals", () => {
  const rows = [
    { PROFILE_CODE: "A", DECISION_ALIGNMENT: "PASSED_NOT_SOLD", DECISIONS: 5 },
    { PROFILE_CODE: "B", DECISION_ALIGNMENT: "BID_AND_WON", DECISIONS: 2 },
    { PROFILE_CODE: "A", DECISION_ALIGNMENT: "BID_AND_WON", DECISIONS: 1 },
  ];

  it("sums across profiles or filters to one, in outcome order", () => {
    assert.deepEqual(alignmentTotals(rows, null), [
      { key: "BID_AND_WON", decisions: 3 },
      { key: "PASSED_NOT_SOLD", decisions: 5 },
    ]);
    assert.deepEqual(alignmentTotals(rows, "B"), [{ key: "BID_AND_WON", decisions: 2 }]);
    assert.deepEqual(alignmentTotals([], null), []);
  });

  it("labels profiles readably", () => {
    assert.equal(profileLabel("YOUNG_TALENT_HUNTER"), "Young Talent Hunter");
  });
});
