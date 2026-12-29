/** Unit tests for the pure 3D hall logic: npm test */
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { Snapshot } from "./api/auction-types.ts";
import { CAMERA_PRESETS, framedPosition, hallView, pixelRatioRange, seatLayout, webglAvailable } from "./hall.ts";

function snap(status: string, lot: Partial<Snapshot["current_lot"]> | null = {}): Snapshot {
  return {
    auction: { status },
    current_lot: lot === null ? null : { player_name: "A Player", current_bid_paise: 300_000_000, leading_franchise_code: "CSK", ...lot },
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
