/**
 * Unit tests for the pure Solo logic, run with Node's built-in test runner (no extra
 * dependency): npm test
 */
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { AuctionEvent, LotView, Snapshot } from "./api/auction-types.ts";
import { EMPTY, acceptRest, apply, bidBlock, explainRejection, hostControls, mergeFeed, seasonPlayability, withHistory, withResults } from "./solo.ts";
import type { StoredBid } from "./solo.ts";

const LOT: LotView = {
  lot_id: "lot-1", lot_number: 1, round: 1, player_id: "p1", player_name: "A Player",
  country: "India", is_overseas: false, role: "BOWLER", status: "BIDDING",
  reserve_price_paise: 200_000_000, current_bid_paise: null, leading_franchise_code: null,
  next_bid_paise: 200_000_000, bid_count: 0, version: 1, deadline_at: null,
}; // prettier-ignore

function snapshot(over: Partial<Snapshot> = {}, seq = 10): Snapshot {
  return {
    server_time: "2026-12-29T00:00:00Z",
    auction: {
      id: "a1", name: "Solo", season_year: 2026, status: "BIDDING_OPEN", paused_from: null,
      mode: "SOLO", rule_mode: "SIMULATION", assumption_preset: "P", round: 1, version: 1,
      event_sequence: seq,
    },
    rules: [
      { rule_id: "R-03", key: "squad_max", value: 25, status: "OFFICIAL", description: "", essential: true, officially_confirmed: true },
      { rule_id: "R-05", key: "overseas_squad_max", value: 8, status: "OFFICIAL", description: "", essential: true, officially_confirmed: true },
    ],
    current_lot: LOT,
    lots: { total: 10, queued: 5, sold: 3, unsold: 1, bidding: 1 },
    participants: [
      {
        seat: 1, franchise_code: "MI", franchise_name: "Mumbai Indians", participant_type: "HUMAN",
        display_name: "Me", is_you: true,
        balance: {
          total_purse_paise: 0, retained_spend_paise: 0, starting_purse_paise: 10_000_000_000,
          spent_paise: 0, remaining_purse_paise: 10_000_000_000, max_affordable_bid_paise: 9_000_000_000,
          squad_count: 10, overseas_count: 2, retained_count: 10,
        },
      },
    ],
    you: { is_host: true, seat: 1, franchise_code: "MI" },
    ...over,
  } as Snapshot; // prettier-ignore
}

function event(sequence: number, event_type: string, payload: Record<string, unknown> = {}): AuctionEvent {
  return { type: "event", sequence, event_type, payload, occurred_at: "2026-12-29T00:00:01Z" };
}

describe("live state", () => {
  it("adopts a snapshot as authoritative", () => {
    const { state } = apply(EMPTY, { type: "snapshot", sequence: 10, state: snapshot() });
    assert.equal(state.sequence, 10);
    assert.equal(state.snapshot?.auction.id, "a1");
  });

  it("applies an accepted bid in place and adds it to the feed", () => {
    const start = apply(EMPTY, { type: "snapshot", sequence: 10, state: snapshot() }).state;
    const bid = event(11, "bid.accepted", {
      ...LOT, current_bid_paise: 200_000_000, leading_franchise_code: "CSK", version: 2,
      amount_paise: 200_000_000, franchise_code: "CSK", participant_type: "AI",
    }); // prettier-ignore
    const { state, resync } = apply(start, bid);
    assert.equal(resync, null);
    assert.equal(state.sequence, 11);
    assert.equal(state.snapshot?.current_lot?.leading_franchise_code, "CSK");
    assert.equal(state.snapshot?.current_lot?.version, 2);
    assert.equal(state.feed[0].franchise_code, "CSK");
    assert.equal(state.feed[0].participant_type, "AI");
  });

  it("ignores duplicate and stale events", () => {
    const start = apply(EMPTY, { type: "snapshot", sequence: 10, state: snapshot() }).state;
    const dup = apply(start, event(10, "bid.accepted", { lot_id: "lot-1" }));
    assert.equal(dup.state, start);
    assert.equal(dup.resync, null);
  });

  it("asks for a resync after a gap without applying the event", () => {
    const start = apply(EMPTY, { type: "snapshot", sequence: 10, state: snapshot() }).state;
    const { state, resync } = apply(start, event(13, "bid.accepted", { lot_id: "lot-1" }));
    assert.equal(resync, "after");
    assert.equal(state.sequence, 10);
  });

  it("asks for a full snapshot when an event changes data it cannot describe", () => {
    const start = apply(EMPTY, { type: "snapshot", sequence: 10, state: snapshot() }).state;
    const sold = apply(start, event(11, "lot.sold", { player_name: "A Player", franchise_code: "MI", price_paise: 5 }));
    assert.equal(sold.resync, "full");
    assert.equal(sold.state.feed[0].kind, "sold");
  });

  it("a reconnect snapshot replaces stale state and the feed keeps going", () => {
    let state = apply(EMPTY, { type: "snapshot", sequence: 10, state: snapshot() }).state;
    state = apply(state, event(11, "bid.accepted", { ...LOT, franchise_code: "CSK", amount_paise: 1 })).state;
    const fresh = snapshot({ current_lot: { ...LOT, leading_franchise_code: "RR", version: 9 } }, 20);
    state = apply(state, { type: "snapshot", sequence: 20, state: fresh }).state;
    assert.equal(state.sequence, 20);
    assert.equal(state.snapshot?.current_lot?.leading_franchise_code, "RR");
    assert.equal(state.feed.length, 1);
  });

  it("never moves backwards when adopting a REST response", () => {
    const state = apply(EMPTY, { type: "snapshot", sequence: 10, state: snapshot() }).state;
    assert.equal(acceptRest(state, snapshot({}, 5)), state);
    assert.equal(acceptRest(state, snapshot({}, 12)).sequence, 12);
  });
});

describe("bid eligibility", () => {
  it("allows a bid only when the lot is open and nothing blocks it", () => {
    assert.equal(bidBlock(snapshot(), null), null);
  });

  it("explains every block", () => {
    const s = snapshot();
    assert.equal(bidBlock({ ...s, auction: { ...s.auction, status: "SOLD" } }, null), "NOT_OPEN");
    assert.equal(bidBlock({ ...s, current_lot: { ...LOT, leading_franchise_code: "MI" } }, null), "LEADING");
    assert.equal(bidBlock(s, "lot-1"), "PASSED");
    assert.equal(bidBlock({ ...s, current_lot: { ...LOT, next_bid_paise: 9_500_000_000 } }, null), "CANNOT_AFFORD");
    const full = { ...s.participants[0], balance: { ...s.participants[0].balance!, squad_count: 25 } };
    assert.equal(bidBlock({ ...s, participants: [full] }, null), "SQUAD_FULL");
    const os = { ...s.participants[0], balance: { ...s.participants[0].balance!, overseas_count: 8 } };
    assert.equal(bidBlock({ ...s, participants: [os], current_lot: { ...LOT, is_overseas: true } }, null), "OVERSEAS_FULL");
    assert.equal(bidBlock({ ...s, participants: [{ ...s.participants[0], is_you: false }] }, null), "NOT_SEATED");
  });
});

describe("host controls", () => {
  it("offers nothing to a non-host", () => {
    const s = snapshot({ you: { is_host: false, seat: 1, franchise_code: "MI" } });
    assert.ok(Object.values(hostControls(s)).every((v) => v === false));
  });

  it("follows the lifecycle", () => {
    const at = (status: Snapshot["auction"]["status"], lots = {}) => {
      const s = snapshot();
      return hostControls({ ...s, auction: { ...s.auction, status }, lots: { ...s.lots, ...lots } });
    };
    assert.equal(at("READY").start, true);
    assert.equal(at("PLAYER_PRESENTED").open, true);
    assert.equal(at("SOLD").present, true);
    assert.equal(at("SOLD", { queued: 0 }).present, false);
    assert.equal(at("SOLD", { queued: 0 }).complete, true);
    assert.equal(at("UNSOLD", { queued: 0, unsold: 2 }).nextRound, true);
    assert.equal(at("BIDDING_OPEN").present, false);
    assert.equal(at("PAUSED").resume, true);
    const ready = snapshot({ readiness: [{ name: "x", ok: true, detail: "" }] });
    assert.equal(hostControls({ ...ready, auction: { ...ready.auction, status: "CONFIGURING" } }).lock, true);
    const notReady = snapshot({ readiness: [{ name: "x", ok: false, detail: "" }] });
    assert.equal(hostControls({ ...notReady, auction: { ...notReady.auction, status: "CONFIGURING" } }).lock, false);
  });
});

describe("bid history", () => {
  const stored = (seq: number, at: string, code = "CSK"): StoredBid => ({
    id: `b${seq}`, lot_id: "lot-1", player_name: "A Player", franchise_code: code,
    participant_type: "AI", amount_paise: 200_000_000 + seq * 5_000_000, sequence: seq, created_at: at,
  }); // prettier-ignore
  const live = (eventSeq: number, bidSeq: number, at: string) => ({
    type: "event" as const, sequence: eventSeq, event_type: "bid.accepted", occurred_at: at,
    payload: { ...LOT, bid_sequence: bidSeq, franchise_code: "RR", amount_paise: 1, participant_type: "AI" },
  }); // prettier-ignore

  it("loads stored history in chronological order", () => {
    const s = withHistory(EMPTY, [stored(2, "2026-12-29T00:00:02Z"), stored(1, "2026-12-29T00:00:01Z")]);
    assert.deepEqual(s.feed.map((f) => f.key), ["bid:lot-1:1", "bid:lot-1:2"]);
    assert.equal(s.feed[0].player_name, "A Player");
  });

  it("never duplicates a bid seen both live and in stored history", () => {
    let s = apply(EMPTY, { type: "snapshot", sequence: 10, state: snapshot() }).state;
    s = apply(s, live(11, 1, "2026-12-29T00:00:01Z")).state;
    s = withHistory(s, [stored(1, "2026-12-29T00:00:01Z"), stored(2, "2026-12-29T00:00:02Z")]);
    s = withHistory(s, [stored(1, "2026-12-29T00:00:01Z"), stored(2, "2026-12-29T00:00:02Z")]);
    assert.deepEqual(s.feed.map((f) => f.key), ["bid:lot-1:1", "bid:lot-1:2"]);
  });

  it("keeps order across a reconnect that back-fills missed bids", () => {
    let s = apply(EMPTY, { type: "snapshot", sequence: 10, state: snapshot() }).state;
    s = apply(s, live(11, 1, "2026-12-29T00:00:01Z")).state;
    // Disconnected while bids 2 and 3 happened; the reconnect snapshot is followed by history.
    s = apply(s, { type: "snapshot", sequence: 20, state: snapshot({}, 20) }).state;
    s = withHistory(s, [stored(3, "2026-12-29T00:00:03Z"), stored(2, "2026-12-29T00:00:02Z"), stored(1, "2026-12-29T00:00:01Z")]);
    s = apply(s, live(21, 4, "2026-12-29T00:00:04Z")).state;
    assert.deepEqual(s.feed.map((f) => f.key), ["bid:lot-1:1", "bid:lot-1:2", "bid:lot-1:3", "bid:lot-1:4"]);
  });

  it("bounds the feed and keeps the newest entries", () => {
    const many = Array.from({ length: 600 }, (_, i) => stored(i + 1, new Date(Date.UTC(2026, 11, 29, 0, 0, i)).toISOString()));
    const feed = mergeFeed([], many.map((b) => withHistory(EMPTY, [b]).feed[0]));
    assert.equal(feed.length, 500);
    assert.equal(feed.at(-1)?.key, "bid:lot-1:600");
  });

  it("records withdrawals as feed notices", () => {
    const s = apply(EMPTY, { type: "snapshot", sequence: 10, state: snapshot() }).state;
    const w = apply(s, event(11, "lot.withdrawn", { ...LOT, status: "WITHDRAWN" }));
    assert.equal(w.resync, "full");
    assert.equal(w.state.feed[0].kind, "info");
    assert.match(w.state.feed[0].text, /withdrawn/);
  });
});

describe("withdraw and cancel", () => {
  const at = (status: Snapshot["auction"]["status"], lot: Partial<LotView> = {}) => {
    const s = snapshot();
    return hostControls({ ...s, auction: { ...s.auction, status }, current_lot: { ...LOT, ...lot } });
  };
  it("allows withdrawal only while the player has no bids", () => {
    assert.equal(at("PLAYER_PRESENTED", { status: "PRESENTED" }).withdraw, true);
    assert.equal(at("BIDDING_OPEN", { bid_count: 0 }).withdraw, true);
    assert.equal(at("BIDDING_OPEN", { bid_count: 3 }).withdraw, false);
    assert.equal(at("SOLD", { status: "SOLD" }).withdraw, false);
  });
  it("allows cancellation in any non-final state only", () => {
    assert.equal(at("CONFIGURING").cancel, true);
    assert.equal(at("BIDDING_OPEN").cancel, true);
    assert.equal(at("COMPLETED").cancel, false);
    assert.equal(at("CANCELLED").cancel, false);
  });
  it("explains rejected bids in plain language", () => {
    assert.match(explainRejection("STALE_STATE", "x"), /Another franchise bid first/);
    assert.equal(explainRejection("SOMETHING_NEW", "Server text"), "Server text");
  });
});

describe("season playability", () => {
  const base = { simulation_eligible: true, historical_eligible: false, has_auction: true };
  it("needs an explicit preset when rules are incomplete", () => {
    assert.deepEqual(seasonPlayability(base, ["P"]), { playable: true, needsPreset: true, reason: "Needs labelled simulation assumptions" });
  });
  it("never offers seasons without data or rules", () => {
    assert.equal(seasonPlayability(base, []).playable, false);
    assert.equal(seasonPlayability({ ...base, simulation_eligible: false }, ["P"]).playable, false);
    assert.equal(seasonPlayability({ ...base, has_auction: false }, ["P"]).playable, false);
  });
  it("plays verified seasons without a preset", () => {
    assert.equal(seasonPlayability({ ...base, historical_eligible: true }, []).needsPreset, false);
  });
});

describe("result history after a refresh", () => {
  it("restores SOLD and UNSOLD with the same keys as live events, so nothing duplicates", () => {
    const live = apply(
      { ...EMPTY, sequence: 9, snapshot: snapshot({}, 9) },
      event(10, "lot.sold", { lot_id: "lot-1", player_name: "A Player", franchise_code: "MI", price_paise: 300_000_000 }),
    ).state;
    const restored = withResults(live, [
      { lot_id: "lot-1", player_name: "A Player", outcome: "SOLD", franchise_code: "MI", price_paise: 300_000_000, decided_at: "2026-12-29T00:00:01Z" },
      { lot_id: "lot-2", player_name: "B Player", outcome: "UNSOLD", franchise_code: null, price_paise: null, decided_at: "2026-12-29T00:00:05Z" },
    ]);
    const results = restored.feed.filter((f) => f.key.startsWith("result:"));
    assert.deepEqual(results.map((f) => f.key), ["result:lot-1:lot.sold", "result:lot-2:lot.unsold"]);
    assert.equal(results[0].text, "A Player sold to MI");
    assert.equal(results[1].text, "B Player went unsold");
    assert.equal(results[1].franchise_code, null);
  });

  it("skips results without a timestamp instead of misordering them", () => {
    const s = withResults(EMPTY, [{ lot_id: "x", player_name: "P", outcome: "SOLD", franchise_code: "MI", price_paise: 1 }]);
    assert.equal(s.feed.length, 0);
  });
});