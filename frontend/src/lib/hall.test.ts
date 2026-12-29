/** Unit tests for the pure 3D hall logic: npm test */
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { Snapshot } from "./api/auction-types.ts";
import { CAMERA_PRESETS, framedPosition, hallView, pixelRatioRange, seatLayout, webglAvailable } from "./hall.ts";
import { HALL_ASSETS, resolveAssetUrl, scaleToHeight } from "./hallAssets.ts";

function snap(status: string, lot: Partial<Snapshot["current_lot"]> | null = {}): Snapshot {
  return {
    auction: { status },
    current_lot: lot === null ? null : { player_name: "A Player", role: "BOWLER", country: "India", is_overseas: false, reserve_price_paise: 200_000_000, current_bid_paise: 300_000_000, leading_franchise_code: "CSK", ...lot },
    participants: [
      { franchise_code: "MI", is_you: true },
      { franchise_code: "CSK", is_you: false },
    ],
  } as unknown as Snapshot;
}

describe("hall view", () => {
  it("passes the current player bid leader and status into the scene", () => {
    const v = hallView(snap("BIDDING_OPEN"));
    assert.equal(v.status, "BIDDING_OPEN");
    assert.equal(v.playerName, "A Player");
    assert.equal(v.currentBidPaise, 300_000_000);
    assert.equal(v.role, "BOWLER");
    assert.equal(v.country, "India");
    assert.equal(v.isOverseas, false);
    assert.equal(v.basePricePaise, 200_000_000);
    assert.equal(v.leadingFranchise, "CSK");
    assert.deepEqual(v.franchises, [
      { code: "MI", isYou: true, leading: false },
      { code: "CSK", isYou: false, leading: true },
    ]);
  });

  it("shows no player between lots or before the auction starts", () => {
    for (const status of ["RUNNING", "CONFIGURING", "READY"]) {
      const v = hallView(snap(status));
      assert.equal(v.playerName, null);
      assert.equal(v.currentBidPaise, null);
      assert.equal(v.role, null);
      assert.equal(v.basePricePaise, null);
      assert.equal(v.leadingFranchise, null);
    }
    assert.equal(hallView(snap("BIDDING_OPEN", null)).playerName, null);
  });
});

describe("hall layout and camera", () => {
  it("places ten distinct franchise tables in front of the stage", () => {
    const seats = seatLayout();
    assert.equal(seats.length, 10);
    assert.equal(new Set(seats.map((s) => s.position.join())).size, 10);
    for (const s of seats) assert.ok(s.position[2] > 0, "every table faces the stage from the front");
  });

  it("pulls the camera back on narrow screens and keeps wide screens unchanged", () => {
    assert.deepEqual(framedPosition("overview", 16 / 9), CAMERA_PRESETS.overview.position);
    const narrow = framedPosition("overview", 0.5);
    assert.ok(narrow[2] > CAMERA_PRESETS.overview.position[2]);
    assert.ok(narrow[2] <= CAMERA_PRESETS.overview.position[2] * 1.9);
  });

  it("caps the pixel ratio", () => {
    assert.deepEqual(pixelRatioRange(3), [1, 1.75]);
    assert.deepEqual(pixelRatioRange(0.5), [1, 1]);
  });
});

describe("asset registry", () => {
  it("uses procedural geometry when no model file is registered", () => {
    assert.equal(resolveAssetUrl("auctioneer", undefined, false), null);
    assert.equal(resolveAssetUrl("unknown", undefined, false), null);
  });

  it("accepts test overrides only outside production and only for local model paths", () => {
    const o = { auctioneer: "/models/characters/missing.glb" };
    assert.equal(resolveAssetUrl("auctioneer", o, false), "/models/characters/missing.glb");
    assert.equal(resolveAssetUrl("auctioneer", o, true), null);
    assert.equal(resolveAssetUrl("auctioneer", { auctioneer: "https://evil.example/x.glb" }, false), null);
    assert.equal(resolveAssetUrl("auctioneer", { auctioneer: "/models/../secret.glb" }, false), null);
  });

  it("scales any model to the slot height", () => {
    assert.equal(scaleToHeight(3.6, HALL_ASSETS.auctioneer.targetHeight), 0.5);
    assert.equal(scaleToHeight(0, 1.8), 1);
  });
});

describe("webgl detection", () => {
  it("reports support only when a context is created", () => {
    assert.equal(webglAvailable(() => ({ getContext: () => ({}) })), true);
    assert.equal(webglAvailable(() => ({ getContext: () => null })), false);
    assert.equal(webglAvailable(() => null), false);
    assert.equal(
      webglAvailable(() => {
        throw new Error("blocked");
      }),
      false,
    );
  });
});
