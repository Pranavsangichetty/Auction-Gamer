/** Unit tests for the 3D hall animation cues: npm test */
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { AuctionEvent, LotView, Snapshot } from "./api/auction-types.ts";
import { NEW_TRACKER, auctioneerPose, defaultEffects, nextCues } from "./hallCues.ts";
import type { CueTracker } from "./hallCues.ts";
import { EMPTY, apply } from "./solo.ts";
import type { FeedItem, LiveState } from "./solo.ts";

const NOW = Date.parse("2026-12-29T10:00:10Z");
const at = (secondsAgo: number) => new Date(NOW - secondsAgo * 1000).toISOString();

function bid(key: string, franchise: string, human = false, secondsAgo = 1): FeedItem {
  return { key, kind: "bid", text: "", player_name: "P", franchise_code: franchise, amount_paise: 1, participant_type: human ? "HUMAN" : "AI", at: at(secondsAgo) };
}
function result(key: string, kind: "sold" | "unsold", franchise: string | null = null): FeedItem {
  return { key, kind, text: "", player_name: "P", franchise_code: franchise, amount_paise: null, participant_type: null, at: at(1) };
}

/** A primed tracker that already knows the given feed. */
function primed(feed: FeedItem[] = [], lotId: string | null = "lot-1"): CueTracker {
  return nextCues(NEW_TRACKER, { feed, status: "BIDDING_OPEN", lotId, serverNow: NOW }).tracker;
}

describe("animation cues from accepted bids", () => {
  it("plays nothing for history already present when the hall opens", () => {
    const r = nextCues(NEW_TRACKER, { feed: [bid("bid:l:1", "CSK")], status: "BIDDING_OPEN", lotId: "lot-1", serverNow: NOW });
    assert.deepEqual(r.cues, []);
    assert.equal(r.tracker.primed, true);
  });

  it("raises the paddle of the correct franchise for an accepted AI bid", () => {
    const r = nextCues(primed(), { feed: [bid("bid:l:1", "RCB")], status: "BIDDING_OPEN", lotId: "lot-1", serverNow: NOW });
    assert.deepEqual(r.cues, [{ type: "bid", key: "bid:l:1", franchise: "RCB", human: false }]);
  });

  it("marks an accepted human bid as human", () => {
    const r = nextCues(primed(), { feed: [bid("bid:l:2", "KKR", true)], status: "BIDDING_OPEN", lotId: "lot-1", serverNow: NOW });
    assert.deepEqual(r.cues, [{ type: "bid", key: "bid:l:2", franchise: "KKR", human: true }]);
  });

  it("never cues a paddle for a rejected bid because rejections never enter the feed", () => {
    // A rejected POST /bids produces no event; the live state and feed are unchanged.
    const before: LiveState = { ...EMPTY, sequence: 5, snapshot: { auction: { status: "BIDDING_OPEN" } } as unknown as Snapshot };
    const t = primed();
    const r = nextCues(t, { feed: before.feed, status: "BIDDING_OPEN", lotId: "lot-1", serverNow: NOW });
    assert.deepEqual(r.cues, []);
  });

  it("plays a replayed or duplicated event only once", () => {
    let t = primed();
    const feed = [bid("bid:l:1", "MI")];
    const first = nextCues(t, { feed, status: "BIDDING_OPEN", lotId: "lot-1", serverNow: NOW });
    t = first.tracker;
    const again = nextCues(t, { feed: [...feed, bid("bid:l:1", "MI")], status: "BIDDING_OPEN", lotId: "lot-1", serverNow: NOW });
    assert.equal(first.cues.length, 1);
    assert.deepEqual(again.cues, []);
  });

  it("ignores a WebSocket event that is replayed with an old sequence", () => {
    const lot = { lot_id: "lot-1", bid_sequence: 3, franchise_code: "SRH", amount_paise: 5, participant_type: "AI", player_name: "P" };
    const snap = { auction: { status: "BIDDING_OPEN", event_sequence: 4 }, current_lot: {} as LotView } as unknown as Snapshot;
    const ev: AuctionEvent = { type: "event", sequence: 5, event_type: "bid.accepted", payload: lot, occurred_at: at(1) };
    const s1 = apply({ ...EMPTY, snapshot: snap, sequence: 4 }, ev).state;
    const s2 = apply(s1, ev).state; // same event delivered twice
    assert.equal(s2, s1);
    const t = primed();
    const r = nextCues(t, { feed: s2.feed, status: "BIDDING_OPEN", lotId: "lot-1", serverNow: NOW });
    assert.equal(r.cues.filter((c) => c.type === "bid").length, 1);
  });

  it("does not replay bids missed during a disconnect when history reloads", () => {
    const r = nextCues(primed(), { feed: [bid("bid:l:9", "DC", false, 40)], status: "SOLD", lotId: "lot-1", serverNow: NOW });
    assert.deepEqual(r.cues, []);
  });
});

describe("presentation and result cues", () => {
  it("presents a new player when the lot changes", () => {
    const r = nextCues(primed([], "lot-1"), { feed: [], status: "PLAYER_PRESENTED", lotId: "lot-2", serverNow: NOW });
    assert.deepEqual(r.cues, [{ type: "present", key: "present:lot-2" }]);
    const again = nextCues(r.tracker, { feed: [], status: "BIDDING_OPEN", lotId: "lot-2", serverNow: NOW });
    assert.deepEqual(again.cues, []);
  });

  it("cues sold with the winning franchise and unsold without one", () => {
    const sold = nextCues(primed(), { feed: [result("result:l:lot.sold", "sold", "GT")], status: "SOLD", lotId: "lot-1", serverNow: NOW });
    assert.deepEqual(sold.cues, [{ type: "sold", key: "result:l:lot.sold", franchise: "GT" }]);
    const unsold = nextCues(primed(), { feed: [result("result:m:lot.unsold", "unsold")], status: "UNSOLD", lotId: "lot-1", serverNow: NOW });
    assert.deepEqual(unsold.cues, [{ type: "unsold", key: "result:m:lot.unsold" }]);
  });

  it("takes the steady auctioneer pose only from confirmed status", () => {
    assert.equal(auctioneerPose("BIDDING_OPEN"), "calling");
    assert.equal(auctioneerPose("SOLD"), "sold");
    assert.equal(auctioneerPose("UNSOLD"), "unsold");
    assert.equal(auctioneerPose("PLAYER_PRESENTED"), "idle");
    assert.equal(auctioneerPose("RUNNING"), "idle");
  });
});

describe("effects and reduced motion", () => {
  it("turns rich effects off for reduced motion and on small screens", () => {
    assert.equal(defaultEffects(false, 1280), true);
    assert.equal(defaultEffects(true, 1280), false);
    assert.equal(defaultEffects(false, 390), false);
  });
});
