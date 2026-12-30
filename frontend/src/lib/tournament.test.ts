/**
 * Unit tests for the tournament display helpers (Phase 9C): npm test
 */
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { fixtureLine, fixturesFor, formatNrr, hostActions, overs, roundsOf } from "./tournament.ts";
import type { Fixture } from "./tournament.ts";

function fixture(over: Partial<Fixture> = {}): Fixture {
  return {
    id: "f1", fixture_number: 1, round: 1, home_code: "CSK", away_code: "MI", status: "SCHEDULED",
    scheduled_at: null, winner_code: null, score: null, result_summary: null, recorded_at: null, ...over,
  }; // prettier-ignore
}

describe("hostActions", () => {
  it("offers only the transitions the server allows", () => {
    assert.deepEqual(hostActions("DRAFT", 0), ["ready", "cancel"]);
    assert.deepEqual(hostActions("READY", 90), ["start", "cancel"]);
    assert.deepEqual(hostActions("IN_PROGRESS", 3), ["cancel"]);
    assert.deepEqual(hostActions("IN_PROGRESS", 0), ["complete", "cancel"]);
    assert.deepEqual(hostActions("COMPLETED", 0), []);
    assert.deepEqual(hostActions("CANCELLED", 0), []);
  });
});

describe("fixture display", () => {
  it("formats balls as overs", () => {
    assert.equal(overs(120), "20");
    assert.equal(overs(117), "19.3");
  });
  it("describes only what was recorded", () => {
    assert.equal(fixtureLine(fixture()), "Not played yet");
    assert.equal(fixtureLine(fixture({ status: "CANCELLED" })), "Cancelled");
    assert.equal(fixtureLine(fixture({ status: "NO_RESULT" })), "No result");
    assert.equal(fixtureLine(fixture({ status: "COMPLETED", winner_code: "MI" })), "MI won");
    const score = { home_runs: 180, home_balls: 120, away_runs: 181, away_balls: 117 };
    assert.equal(fixtureLine(fixture({ status: "COMPLETED", winner_code: "MI", score })), "MI won · CSK 180 (20) v MI 181 (19.3)");
  });
  it("shows a missing net run rate as a dash, never zero", () => {
    assert.equal(formatNrr(null), "—");
    assert.equal(formatNrr(1.5), "+1.500");
    assert.equal(formatNrr(-0.25), "-0.250");
  });
  it("groups by round and filters by franchise", () => {
    const list = [fixture({ id: "a", round: 2 }), fixture({ id: "b", round: 1, home_code: "RR", away_code: "DC" }), fixture({ id: "c", round: 1 })];
    assert.deepEqual(roundsOf(list).map(([r, fs]) => [r, fs.map((f) => f.id)]), [[1, ["b", "c"]], [2, ["a"]]]);
    assert.deepEqual(fixturesFor(list, "DC").map((f) => f.id), ["b"]);
    assert.equal(fixturesFor(list, null).length, 3);
  });
});
