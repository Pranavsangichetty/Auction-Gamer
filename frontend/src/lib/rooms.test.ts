/** Unit tests for the room lobby logic: npm test */
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { Seat, Snapshot } from "./api/auction-types.ts";
import { MODE_INFO, ROOM_LIMITS, codeError, isRoomMode, lobbyControls, lobbySeats, normaliseCode, seatCounts, shareUrl } from "./rooms.ts";

const FR = ["CSK", "DC", "GT", "KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH"].map((code) => ({ code, name: `${code} name` }));

function seat(code: string, type: "HUMAN" | "AI", you = false, n = 1): Seat {
  return { seat: n, franchise_code: code, franchise_name: `${code} name`, participant_type: type, display_name: type === "HUMAN" ? `Owner ${code}` : null, is_you: you, balance: null } as Seat;
}

function snap(mode: string, status: string, participants: Seat[], host = true): Snapshot {
  return { auction: { mode, status }, participants, you: { is_host: host } } as unknown as Snapshot;
}

const humans = (n: number) => FR.slice(0, n).map((f, i) => seat(f.code, "HUMAN", i === 0, i + 1));

describe("mode selection", () => {
  it("describes all three modes with the backend seat limits", () => {
    assert.deepEqual(Object.keys(MODE_INFO), ["SOLO", "HYBRID", "MULTIPLAYER"]);
    assert.deepEqual(ROOM_LIMITS.HYBRID, { min: 2, max: 9 });
    assert.deepEqual(ROOM_LIMITS.MULTIPLAYER, { min: 10, max: 10 });
    assert.equal(isRoomMode("HYBRID"), true);
    assert.equal(isRoomMode("SOLO"), false);
    assert.equal(isRoomMode(null), false);
  });
});

describe("room codes", () => {
  it("normalises case and spaces", () => {
    assert.equal(normaliseCode(" ab cd 12 "), "ABCD12");
  });
  it("rejects empty, malformed and wrong-length codes", () => {
    assert.match(codeError("   ") ?? "", /Enter/);
    assert.match(codeError("AB-12") ?? "", /letters and numbers/);
    assert.match(codeError("AB1") ?? "", /4 to 16/);
    assert.equal(codeError("ab12cd34"), null);
  });
  it("builds a share link carrying only the code", () => {
    assert.equal(shareUrl("https://x.test", "ab12"), "https://x.test/rooms/join?code=AB12");
  });
});

describe("seat rendering", () => {
  it("shows every franchise once as you, human, AI or empty", () => {
    const seats = lobbySeats(FR, [seat("CSK", "HUMAN", true), seat("DC", "HUMAN"), seat("GT", "AI")]);
    assert.equal(seats.length, 10);
    assert.deepEqual(seats.slice(0, 4).map((s) => s.state), ["you", "human", "ai", "empty"]);
    assert.equal(seats[1].display_name, "Owner DC");
    assert.equal(seats[2].display_name, null); // AI seats never carry a person's name
  });
  it("never renders a duplicated franchise or participant twice", () => {
    const seats = lobbySeats([...FR, FR[0]], [seat("CSK", "HUMAN", true), seat("CSK", "HUMAN", true)]);
    assert.equal(seats.length, 10);
    assert.equal(seats.filter((s) => s.franchise_code === "CSK").length, 1);
  });
  it("counts humans, AI and empty seats", () => {
    assert.deepEqual(seatCounts([seat("CSK", "HUMAN"), seat("DC", "AI")]), { humans: 1, ai: 1, empty: 8 });
  });
});

describe("host controls and readiness", () => {
  it("keeps Hybrid locked until two humans join, then lets the host lock", () => {
    const one = lobbyControls(snap("HYBRID", "CONFIGURING", humans(1)));
    assert.equal(one.lock, false);
    assert.match(one.lockReason ?? "", /at least 2 humans/);
    const two = lobbyControls(snap("HYBRID", "CONFIGURING", humans(2)));
    assert.equal(two.lock, true);
    assert.match(two.waiting, /AI fills 8 seats when the host locks/);
  });
  it("needs all ten humans for Multiplayer", () => {
    const nine = lobbyControls(snap("MULTIPLAYER", "CONFIGURING", humans(9)));
    assert.equal(nine.lock, false);
    assert.match(nine.lockReason ?? "", /Waiting for 1 more human$/);
    assert.match(nine.waiting, /1 of 10 seats still open/);
    assert.equal(lobbyControls(snap("MULTIPLAYER", "CONFIGURING", humans(10))).lock, true);
  });
  it("offers start only after lock and only to the host", () => {
    const ready = lobbyControls(snap("HYBRID", "READY", humans(2)));
    assert.equal(ready.lock, false);
    assert.equal(ready.start, true);
    const guest = lobbyControls(snap("HYBRID", "READY", humans(2), false));
    assert.equal(guest.start, false);
    assert.match(guest.startReason ?? "", /Only the host/);
    assert.match(lobbyControls(snap("HYBRID", "CONFIGURING", humans(3), false)).lockReason ?? "", /Only the host/);
  });
});
