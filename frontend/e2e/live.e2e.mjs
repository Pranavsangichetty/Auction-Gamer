/**
 * Live multi-human auction browser test (Phase 8C).
 *
 * Real stack as in solo.e2e.mjs: the API on the isolated TEST database, the Next.js app and the
 * installed Microsoft Edge headless. Three humans bid from separate authenticated browser
 * contexts in a Hybrid room, then a ten-human Multiplayer room is checked (seven extra humans
 * are registered and seated through the public API). Every wait is on a real server-driven
 * condition. Usage: npm run test:e2e:live
 */
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { setTimeout as sleep } from "node:timers/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND = path.resolve(HERE, "..");
const BACKEND = path.resolve(FRONTEND, "..", "backend");
const API_PORT = 8100;
const WEB_PORT = 3100;
const WEB = `http://localhost:${WEB_PORT}`;
const API = `http://127.0.0.1:${API_PORT}/api/v1`;
const PYTHON = path.join(BACKEND, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const ARTIFACTS = path.join(HERE, "artifacts");
const PASSWORD = "Gavel-Strike-Paddle-42";
const LONG = 120_000;

const children = [];
const results = [];
const pages = [];

function start(name, cmd, args, opts) {
  const child = spawn(cmd, args, { ...opts, stdio: ["ignore", "pipe", "pipe"], shell: process.platform === "win32" && cmd === "npx" });
  child.output = "";
  child.stdout.on("data", (d) => (child.output += d));
  child.stderr.on("data", (d) => (child.output += d));
  child.label = name;
  children.push(child);
  return child;
}

function stop(child) {
  if (!child || child.exitCode !== null) return;
  if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"]);
  else child.kill("SIGTERM");
}

async function waitFor(what, check, timeout = 60_000) {
  const until = Date.now() + timeout;
  for (;;) {
    try {
      if (await check()) return;
    } catch {
      /* not ready yet */
    }
    if (Date.now() > until) throw new Error(`Timed out waiting for ${what}`);
    await sleep(250);
  }
}

const startApi = () => start("api", PYTHON, ["-m", "scripts.e2e_server", "--port", String(API_PORT), "--origin", WEB], { cwd: BACKEND });
const apiUp = async () => (await fetch(`${API}/health`)).ok;

async function step(name, fn) {
  const t = Date.now();
  try {
    await fn();
    results.push(name);
    console.log(`ok   ${name} (${Date.now() - t} ms)`);
  } catch (err) {
    console.log(`FAIL ${name}: ${err.message}`);
    for (const [label, p] of pages) {
      const text = await p.locator("main").innerText().catch(() => "(no page text)");
      console.log(`--- ${label} at ${p.url()} ---\n${text.slice(0, 1200)}`);
    }
    throw err;
  }
}

const badge = (page, text) => page.getByRole("main").getByText(text, { exact: true }).first();
const feedKeys = (page) => page.$$eval("[data-feed-key]", (els) => els.map((e) => e.getAttribute("data-feed-key")));
const feedEntry = (page, key) => page.locator(`[data-feed-key="${key}"]`).innerText();
const controller = (page, code) => page.locator(`[data-controller="${code}"]`).innerText();

async function shot(page, name) {
  mkdirSync(ARTIFACTS, { recursive: true });
  await page.screenshot({ path: path.join(ARTIFACTS, `${name}.png`), fullPage: true });
}

async function signUp(browser, label) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(30_000);
  page.on("dialog", (d) => d.accept());
  pages.push([label, page]);
  await page.goto(`${WEB}/register`);
  await page.getByLabel("Owner name").fill(`E2E ${label}`);
  await page.getByLabel("Email").fill(`e2e-${label}-${Date.now()}@example.com`);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.getByRole("button", { name: /claim your franchise seat/i }).click();
  await page.waitForURL("**/war-room");
  return page;
}

/** A user seated through the public API only, as another device would. */
async function apiHuman(label, roomId, code, franchise) {
  const headers = { "Content-Type": "application/json", Origin: WEB, "X-AG-CSRF": "1" };
  const r = await fetch(`${API}/auth/register`, {
    method: "POST",
    headers,
    body: JSON.stringify({ email: `e2e-${label}-${Date.now()}@example.com`, password: PASSWORD, display_name: `E2E ${label}` }),
  });
  if (r.status !== 201) throw new Error(`register ${label}: ${r.status} ${await r.text()}`);
  const { access_token } = await r.json();
  const j = await fetch(`${API}/auctions/${roomId}/join`, {
    method: "POST",
    headers: { ...headers, Authorization: `Bearer ${access_token}` },
    body: JSON.stringify({ join_code: code, franchise_code: franchise }),
  });
  if (j.status !== 201) throw new Error(`join ${label} as ${franchise}: ${j.status} ${await j.text()}`);
  return access_token;
}

async function createRoom(page, mode) {
  const t0 = Date.now();
  await page.goto(`${WEB}/rooms/new?mode=${mode}`);
  const season = page.getByRole("button", { name: /^2026/ });
  // In dev mode a route evicted after inactivity is recompiled on the next visit; allow for it.
  await waitFor("2026 to become selectable", () => season.isEnabled(), LONG);
  console.log(`     ${mode} creation page ready after ${Date.now() - t0} ms`);
  await season.click();
  await page.getByRole("button", { name: /^CSK/ }).click();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: mode === "HYBRID" ? "Create Hybrid room" : "Create Multiplayer room" }).click();
  await page.waitForURL(/\/rooms\/[0-9a-f-]{36}$/);
  await badge(page, "Live").waitFor();
  return { url: page.url(), id: page.url().split("/").pop(), code: await page.locator("[data-room-code]").getAttribute("data-room-code") };
}

async function joinRoom(page, code, franchise, url) {
  await page.goto(`${WEB}/rooms/join?code=${code}`);
  await page.getByRole("button", { name: new RegExp(`^${franchise}`) }).click();
  await page.getByRole("button", { name: `Join as ${franchise}` }).click();
  await page.waitForURL(url);
  await badge(page, "Live").waitFor();
}

/** Click Bid until the server confirms a bid by this user in the feed (AI may bid first). */
async function humanBid(page) {
  const mine = () => page.locator("[data-feed-key]", { hasText: "Your bid" }).count();
  const before = await mine();
  await waitFor("a server-confirmed human bid", async () => {
    if ((await mine()) > before) return true;
    const b = page.getByRole("button", { name: /^Bid ₹/ });
    if (await b.isEnabled()) await b.click();
    await sleep(400);
    return (await mine()) > before;
  }, 60_000);
  const keys = await page.$$eval("[data-feed-key]", (els) => els.filter((e) => e.textContent.includes("Your bid")).map((e) => e.getAttribute("data-feed-key")));
  return keys[0]; // newest first
}

async function openLot(host) {
  await host.getByRole("button", { name: "Present next player" }).click();
  await host.getByRole("button", { name: "Open bidding" }).click();
  await badge(host, "Bidding open").waitFor();
}

async function main() {
  let api = startApi();
  await waitFor("the API on the test database", apiUp, 180_000);
  start("web", "npx", ["next", "dev", "-p", String(WEB_PORT)], {
    cwd: FRONTEND,
    env: { ...process.env, API_ORIGIN: `http://127.0.0.1:${API_PORT}`, NEXT_TELEMETRY_DISABLED: "1" },
  });
  await waitFor("the web app", async () => (await fetch(`${WEB}/login`)).ok, 180_000);
  const browser = await chromium.launch({ channel: "msedge", headless: !process.env.E2E_HEADED });

  try {
    let host, g1, g2, room;
    const humans = ["CSK", "DC", "GT"];

    await step("L1. three humans fill a Hybrid room from separate browsers", async () => {
      [host, g1, g2] = [await signUp(browser, "host"), await signUp(browser, "guest1"), await signUp(browser, "guest2")];
      room = await createRoom(host, "HYBRID");
      await joinRoom(g1, room.code, "DC", room.url);
      await joinRoom(g2, room.code, "GT", room.url);
      await waitFor("three humans in the host lobby", async () => (await host.locator('[data-seat-state="human"]').count()) === 2, 15_000);
    });

    await step("L2. lock and start reach every participant with the right identity", async () => {
      await host.getByRole("button", { name: "Lock room and fill AI seats" }).click();
      await host.getByRole("button", { name: "Start auction" }).click();
      for (const p of [host, g1, g2]) await p.getByRole("heading", { name: "Your paddle" }).waitFor({ timeout: 30_000 });
      for (const [p, code] of [[host, "CSK"], [g1, "DC"], [g2, "GT"]]) {
        if ((await controller(p, code)) !== "You") throw new Error(`${code} should be "You" on its own page`);
      }
      if ((await controller(g1, "CSK")) !== "E2E host" || (await controller(g1, "GT")) !== "E2E guest2") throw new Error("other humans not named");
      const ai = await g1.$$eval("[data-controller]", (els) => els.filter((e) => e.textContent === "AI").length);
      if (ai !== 7) throw new Error(`expected 7 AI franchises, saw ${ai}`);
      await g1.getByText("Hybrid", { exact: true }).first().waitFor();
      if (await g1.getByRole("button", { name: "Present next player" }).count()) throw new Error("guests must not see host controls");
    });

    let g1Key, g2Key;
    await step("L3. one human's bid reaches every other participant", async () => {
      await g2.getByRole("button", { name: "Open 3D hall" }).click();
      await g2.locator("[data-hall-state=ready] canvas").waitFor({ timeout: 60_000 });
      await openLot(host);
      g1Key = await humanBid(g1);
      for (const p of [host, g2]) {
        await waitFor(`DC's bid on another page`, async () => (await feedKeys(p)).includes(g1Key), 10_000);
        const text = await feedEntry(p, g1Key);
        if (!text.includes("DC") || !text.includes("Human bid")) throw new Error(`other clients should see DC's human bid, saw "${text}"`);
      }
      const cues = JSON.parse((await g2.getByRole("region", { name: "3D auction hall" }).getAttribute("data-hall-cues")) || "[]");
      const cue = cues.find((c) => c.key === g1Key);
      if (!cue || cue.franchise !== "DC" || !cue.human) throw new Error(`guest2's hall should raise DC's paddle: ${JSON.stringify(cue)}`);
      await shot(g2, "live-3d-hall-dc-bid");
    });

    await step("L4. a second human bids and the first is told they were outbid", async () => {
      g2Key = await humanBid(g2);
      for (const p of [host, g1]) await waitFor("GT's bid elsewhere", async () => (await feedKeys(p)).includes(g2Key), 10_000);
      if (!(await feedEntry(host, g2Key)).includes("GT")) throw new Error("GT bid not attributed");
      await g1.getByText(/placed a higher bid\. You are no longer leading\./).first().waitFor({ timeout: 30_000 });
      await shot(g1, "live-human-bid-accepted");
    });

    await step("L5. AI bids only for AI franchises", async () => {
      await waitFor("an AI bid", async () => (await host.locator("[data-feed-key]", { hasText: "AI bid" }).count()) > 0, 60_000);
      const ai = await host.$$eval("[data-feed-key]", (els) => els.filter((e) => e.textContent.includes("AI bid")).map((e) => e.textContent));
      const wrong = ai.filter((t) => humans.some((c) => t.startsWith(c)));
      if (wrong.length) throw new Error(`AI bid for a human franchise: ${wrong.join(" | ")}`);
      await shot(host, "live-hybrid-human-and-ai");
    });

    await step("L6. a stale bid is rejected and animates nothing", async () => {
      const hall = g2.getByRole("region", { name: "3D auction hall" });
      const before = JSON.parse((await hall.getAttribute("data-hall-cues")) || "[]").filter((c) => c.franchise === "DC").length;
      const status = await g1.evaluate(async () => {
        const r = await fetch("/api/v1/auth/refresh", { method: "POST", headers: { "X-AG-CSRF": "1" } });
        const { access_token } = await r.json();
        const h = { Authorization: `Bearer ${access_token}`, "Content-Type": "application/json" };
        const id = location.pathname.split("/").pop();
        const lot = (await (await fetch(`/api/v1/auctions/${id}/state`, { headers: h })).json()).current_lot;
        const res = await fetch(`/api/v1/auctions/${id}/lots/${lot.lot_id}/bids`, {
          method: "POST",
          headers: h,
          body: JSON.stringify({ amount_paise: lot.next_bid_paise ?? lot.reserve_price_paise, expected_lot_version: 0, idempotency_key: crypto.randomUUID().replace(/-/g, "") }),
        });
        return res.status;
      });
      if (status < 400) throw new Error(`stale bid accepted (${status})`);
      await sleep(2000);
      const after = JSON.parse((await hall.getAttribute("data-hall-cues")) || "[]").filter((c) => c.franchise === "DC").length;
      if (after !== before) throw new Error("a rejected bid animated a paddle on another client");
    });

    await step("L7. the sale is the same for everyone", async () => {
      await waitFor("the lot result", async () => (await host.getByRole("button", { name: "Present next player" }).count()) > 0, LONG);
      const lines = [];
      for (const p of [host, g1, g2]) {
        await waitFor("the result entry", async () => (await p.locator("[data-feed-key^='result:']").count()) > 0, 15_000);
        lines.push(await p.locator("[data-feed-key^='result:']").first().innerText());
      }
      if (new Set(lines).size !== 1) throw new Error(`clients disagree on the result: ${lines.join(" | ")}`);
      // The result event lands first; the authoritative snapshot follows through a full resync.
      const hall = g2.getByRole("region", { name: "3D auction hall" });
      await waitFor("the 3D hall to show the result", async () => ["SOLD", "UNSOLD"].includes(await hall.getAttribute("data-hall-status")), 10_000);
      const hallStatus = await hall.getAttribute("data-hall-status");
      const expected = lines[0].includes("sold to") ? "SOLD" : "UNSOLD";
      if (hallStatus !== expected) throw new Error(`3D hall shows ${hallStatus} but the feed says ${expected}`);
      if (expected === "SOLD") {
        const winner = lines[0].match(/sold to ([A-Z]+)/)?.[1];
        const cue = JSON.parse((await hall.getAttribute("data-hall-cues")) || "[]").find((c) => c.type === "sold");
        if (!cue || cue.franchise !== winner) throw new Error(`3D sold cue ${JSON.stringify(cue)} does not match winner ${winner}`);
      }
      console.log(`     everyone saw: ${lines[0].replace(/\s+/g, " ")}`);
    });

    await step("L8. a refresh restores identity and bid history without duplicates", async () => {
      const before = await feedKeys(g1);
      await g1.reload();
      await badge(g1, "In sync").waitFor();
      if ((await controller(g1, "DC")) !== "You") throw new Error("identity lost after refresh");
      const after = await feedKeys(g1);
      const missing = before.filter((k) => !after.includes(k));
      if (missing.length) throw new Error(`history lost: ${missing.join(", ")}`);
      if (new Set(after).size !== after.length) throw new Error("duplicate history entries");
      if (!(await feedEntry(g1, g1Key)).includes("Your bid")) throw new Error("own bid not attributed after refresh");
    });

    await step("L9. an API outage disables bidding then everyone recovers", async () => {
      const cuesBefore = JSON.parse((await g2.getByRole("region", { name: "3D auction hall" }).getAttribute("data-hall-cues")) || "[]").length;
      stop(api);
      for (const p of [host, g1, g2]) await badge(p, "Reconnecting").waitFor({ timeout: 30_000 });
      await g1.getByText(/Connection lost\. Reconnecting/).waitFor();
      const bid = g1.getByRole("button", { name: /^Bid/ });
      if (await bid.isEnabled()) throw new Error("bidding must be disabled while disconnected");
      api = startApi();
      await waitFor("the API to restart", apiUp, 180_000);
      for (const p of [host, g1, g2]) await badge(p, "Live").waitFor({ timeout: 60_000 });
      await g1.getByText("You are back in the auction. The latest state and bid history are restored.").waitFor();
      if ((await controller(g1, "DC")) !== "You") throw new Error("seat ownership changed after reconnect");
      await sleep(1500);
      const cuesAfter = JSON.parse((await g2.getByRole("region", { name: "3D auction hall" }).getAttribute("data-hall-cues")) || "[]").length;
      if (cuesAfter !== cuesBefore) throw new Error("the reconnect replayed animations");
    });

    await step("L10. pause and resume are shared and block bidding", async () => {
      await openLot(host);
      await host.getByRole("button", { name: "Pause" }).click();
      for (const p of [g1, g2]) await badge(p, "Paused").waitFor({ timeout: 15_000 });
      if (await g1.getByRole("button", { name: /^Bid/ }).isEnabled()) throw new Error("bidding allowed while paused");
      await host.getByRole("button", { name: "Resume" }).click();
      for (const p of [g1, g2]) await badge(p, "Bidding open").waitFor({ timeout: 15_000 });
      await g1.setViewportSize({ width: 390, height: 844 });
      await sleep(500);
      const overflow = await g1.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (overflow > 1) throw new Error(`room overflows the phone width by ${overflow}px`);
      await shot(g1, "live-mobile-room");
      await g1.setViewportSize({ width: 1280, height: 900 });
      // The hall's continuous software rendering is not needed after this point; closing it keeps
      // the shared test machine responsive for the dev server's on-demand page compiles.
      await g2.getByRole("button", { name: "Back to 2D only" }).click();
    });

    await step("L11. Multiplayer: ten humans bid with no AI", async () => {
      // Passive diagnostics only: report how the host's session refresh behaves after the outage.
      const t0 = Date.now();
      host.on("requestfinished", async (req) => {
        if (req.url().includes("/auth/refresh")) console.log(`     host refresh ${(await req.response())?.status()} after ${Date.now() - t0} ms`);
      });
      host.on("requestfailed", (req) => {
        if (req.url().includes("/auth/refresh")) console.log(`     host refresh failed (${req.failure()?.errorText}) after ${Date.now() - t0} ms`);
      });
      const mp = await createRoom(host, "MULTIPLAYER");
      await joinRoom(g1, mp.code, "DC", mp.url);
      await joinRoom(g2, mp.code, "GT", mp.url);
      const extra = ["KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH"];
      for (const [i, code] of extra.entries()) await apiHuman(`mp${i}`, mp.id, mp.code, code);
      await waitFor("ten humans", async () => (await host.locator('[data-seat-state="human"]').count()) === 9, 20_000);
      await host.getByRole("button", { name: "Lock room", exact: true }).click();
      await host.getByRole("button", { name: "Start auction" }).click();
      for (const p of [g1, g2]) await p.getByRole("heading", { name: "Your paddle" }).waitFor({ timeout: 30_000 });
      const ai = await g1.$$eval("[data-controller]", (els) => els.filter((e) => e.textContent === "AI").length);
      if (ai !== 0) throw new Error(`Multiplayer shows ${ai} AI franchises`);
      await openLot(host);
      const k1 = await humanBid(g1);
      const k2 = await humanBid(g2);
      for (const k of [k1, k2]) await waitFor("both bids on the host", async () => (await feedKeys(host)).includes(k), 10_000);
      await sleep(4000); // long enough for an AI tick to have acted if one wrongly could
      if (await host.locator("[data-feed-key]", { hasText: "AI bid" }).count()) throw new Error("AI bid in Multiplayer");
      await shot(host, "live-multiplayer-room");
    });

    await step("L12. cancelling ends the auction for everyone and bids are refused", async () => {
      await host.getByRole("button", { name: "Cancel whole auction" }).click();
      for (const p of [host, g1, g2]) await p.getByText(/This auction was cancelled/).waitFor({ timeout: 15_000 });
      const status = await g1.evaluate(async () => {
        const r = await fetch("/api/v1/auth/refresh", { method: "POST", headers: { "X-AG-CSRF": "1" } });
        const { access_token } = await r.json();
        const id = location.pathname.split("/").pop();
        const h = { Authorization: `Bearer ${access_token}`, "Content-Type": "application/json" };
        const s = await (await fetch(`/api/v1/auctions/${id}/state`, { headers: h })).json();
        const lot = s.current_lot;
        const res = await fetch(`/api/v1/auctions/${id}/lots/${lot.lot_id}/bids`, {
          method: "POST",
          headers: h,
          body: JSON.stringify({ amount_paise: lot.next_bid_paise ?? lot.reserve_price_paise, expected_lot_version: lot.version, idempotency_key: crypto.randomUUID().replace(/-/g, "") }),
        });
        return res.status;
      });
      if (status !== 409) throw new Error(`a bid after cancel returned ${status}`);
    });
  } finally {
    await browser.close();
    for (const c of children) stop(c);
  }
}

main()
  .then(() => {
    console.log(`\n${results.length} steps passed`);
    process.exit(0);
  })
  .catch((err) => {
    console.error(`\nE2E failed: ${err.message}`);
    for (const c of children) console.error(`--- ${c.label} output (tail) ---\n${String(c.output).slice(-2000)}`);
    for (const c of children) stop(c);
    process.exit(1);
  });
