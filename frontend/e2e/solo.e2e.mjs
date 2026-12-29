/**
 * Solo Auction Mode end-to-end browser test (Phase 6C with the Phase 7A 3D hall checks).
 *
 * Runs the real stack in a controlled environment:
 * - the API from backend/scripts/e2e_server.py on the isolated TEST database, migrated and
 *   loaded with the committed IPL 2026 dataset (never the development database or live IPL data);
 * - the Next.js app on its own port, proxying /api/v1 to that API;
 * - the installed Microsoft Edge driven headless by playwright-core (no browser download).
 *
 * Every wait is on a visible condition with a generous ceiling; nothing sleeps for a fixed time
 * to make a step pass. Usage: npm run test:e2e   (set E2E_HEADED=1 to watch)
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
const PYTHON = path.join(BACKEND, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const LONG = 120_000; // ceiling for steps that wait on the server clock

const children = [];
const results = [];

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

async function waitFor(what, check, timeout = LONG) {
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

const startApi = () =>
  start("api", PYTHON, ["-m", "scripts.e2e_server", "--port", String(API_PORT), "--origin", WEB], { cwd: BACKEND });

async function apiUp() {
  const r = await fetch(`http://127.0.0.1:${API_PORT}/api/v1/health`);
  return r.ok;
}

async function step(name, fn) {
  const t = Date.now();
  try {
    await fn();
    results.push({ name, ok: true, ms: Date.now() - t });
    console.log(`ok   ${name} (${Date.now() - t} ms)`);
  } catch (err) {
    results.push({ name, ok: false, ms: Date.now() - t, err });
    console.log(`FAIL ${name}: ${err.message}`);
    if (currentPage) {
      const text = await currentPage.locator("main").innerText().catch(() => "(no page text)");
      console.log(`--- page at failure: ${currentPage.url()} ---\n${text.slice(0, 3000)}`);
      const keys = await currentPage
        .$$eval("[data-feed-key]", (els) => els.map((e) => `${e.getAttribute("data-feed-key")} :: ${e.textContent}`))
        .catch(() => []);
      console.log(`--- feed entries (${keys.length}) ---\n${keys.join("\n").slice(0, 4000)}`);
      const cueLog = await currentPage.locator("[data-hall-cues]").getAttribute("data-hall-cues").catch(() => "(no hall)");
      console.log(`--- hall cues ---\n${cueLog}`);
    }
    throw err;
  }
}

let currentPage = null;

const feedKeys = (page) => page.$$eval("[data-feed-key]", (els) => els.map((e) => e.getAttribute("data-feed-key")));
const statusBadge = (page, text) => page.getByRole("main").getByText(text, { exact: true }).first();

/** Distinct colours in a screenshot of the 3D canvas: a blank or failed WebGL canvas has one or two. */
async function renderedColours(page) {
  const png = await page.locator("[data-hall-state=ready] canvas").screenshot();
  return page.evaluate(async (b64) => {
    const bytes = Uint8Array.from(atob(b64), (ch) => ch.charCodeAt(0));
    const bmp = await createImageBitmap(new Blob([bytes], { type: "image/png" }));
    const c = new OffscreenCanvas(bmp.width, bmp.height);
    const ctx = c.getContext("2d");
    ctx.drawImage(bmp, 0, 0);
    const d = ctx.getImageData(0, 0, bmp.width, bmp.height).data;
    const seen = new Set();
    for (let i = 0; i < d.length; i += 4 * 37) seen.add((d[i] >> 3) * 1024 + (d[i + 1] >> 3) * 32 + (d[i + 2] >> 3));
    return { colours: seen.size, width: bmp.width, height: bmp.height };
  }, png.toString("base64"));
}

const THREE_CHUNK = /three|react-three|HallScene/i;
const ARTIFACTS = path.join(HERE, "artifacts");

/** Saves a screenshot of the 3D hall for manual visual inspection (not committed). */
async function shot(page, name) {
  mkdirSync(ARTIFACTS, { recursive: true });
  await page.getByRole("region", { name: "3D auction hall" }).screenshot({ path: path.join(ARTIFACTS, `${name}.png`) });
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
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  page.setDefaultTimeout(30_000);
  currentPage = page;
  page.on("dialog", (d) => d.accept()); // confirmations for withdraw and cancel
  const scripts = [];
  page.on("request", (r) => r.resourceType() === "script" && scripts.push(r.url()));
  const consoleErrors = [];
  page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text()));
  const email = `e2e-${Date.now()}@example.com`;
  const password = "Gavel-Strike-Paddle-42";

  try {
    await step("1. register then log in", async () => {
      await page.goto(`${WEB}/register`);
      await page.getByLabel("Owner name").fill("E2E Owner");
      await page.getByLabel("Email").fill(email);
      await page.getByLabel("Password", { exact: true }).fill(password);
      await page.getByLabel("Confirm password").fill(password);
      await page.getByRole("button", { name: /claim your franchise seat/i }).click();
      await page.waitForURL("**/war-room");
      await page.getByRole("banner").getByRole("button", { name: "Sign out" }).click();
      await page.waitForURL("**/login**");
      await page.getByLabel("Email").fill(email);
      await page.getByLabel("Password").fill(password);
      await page.getByRole("main").getByRole("button").first().click();
      await page.getByRole("link", { name: "Solo auction" }).waitFor();
    });

    await step("2. open Solo mode", async () => {
      await page.getByRole("link", { name: "Solo auction" }).click();
      await page.getByRole("heading", { name: /take your seat/i }).waitFor();
    });

    await step("3. select an available season and franchise", async () => {
      const season = page.getByRole("button", { name: /^2026/ });
      await waitFor("2026 to become selectable", () => season.isEnabled(), 30_000);
      for (const y of ["2022", "2023", "2024", "2025", "2027"]) {
        const b = page.getByRole("button", { name: new RegExp(`^${y}`) });
        if ((await b.count()) && (await b.isEnabled())) throw new Error(`${y} should not be playable`);
      }
      await season.click();
      await page.getByRole("button", { name: /^KKR/ }).click();
      const create = page.getByRole("button", { name: "Create Solo auction" });
      if (await create.isEnabled()) throw new Error("Create must wait for the assumptions acknowledgement");
      await page.getByRole("checkbox").check();
    });

    let roomUrl = "";
    await step("4. create a Solo auction", async () => {
      await page.getByRole("button", { name: "Create Solo auction" }).click();
      await page.waitForURL(/\/solo\/[0-9a-f-]{36}$/);
      roomUrl = page.url();
      await statusBadge(page, "Live").waitFor();
    });

    await step("5. ten seats with nine AI participants", async () => {
      await page.getByText("AI · ", { exact: false }).first().waitFor();
      const seats = await page.locator("section", { hasText: "The ten franchises" }).locator("li").allInnerTexts();
      const ai = seats.filter((t) => t.includes("AI · ")).length;
      const you = seats.filter((t) => /\bYou \(/.test(t)).length;
      if (seats.length !== 10 || ai !== 9 || you !== 1) throw new Error(`seats=${seats.length} ai=${ai} you=${you}`);
    });

    await step("6. lock and start", async () => {
      await page.getByRole("button", { name: "Lock auction" }).click();
      await page.getByRole("button", { name: "Start auction" }).click();
      await page.getByRole("button", { name: "Present next player" }).waitFor();
    });

    await step("3D-1. no 3D code loads until the hall is opened", async () => {
      const early = scripts.filter((u) => THREE_CHUNK.test(u));
      if (early.length) throw new Error(`3D chunks loaded early: ${early.join(", ")}`);
      await page.getByRole("button", { name: "Present next player" }).click();
      await page.getByRole("button", { name: "Withdraw this player" }).waitFor();
    });

    await step("3D-2. the hall renders in the browser with the live player", async () => {
      const errorsBefore = consoleErrors.length;
      await page.getByRole("button", { name: "Open 3D hall" }).click();
      await page.locator("[data-hall-state=ready] canvas").waitFor({ timeout: 60_000 });
      if (!scripts.some((u) => THREE_CHUNK.test(u))) throw new Error("3D chunk was not lazy-loaded on demand");
      const hall = page.getByRole("region", { name: "3D auction hall" });
      const player = await hall.getAttribute("data-hall-player");
      const lotName = await page.locator("h2.text-5xl").first().innerText();
      if (!player || player.toUpperCase() !== lotName.toUpperCase()) throw new Error(`scene player "${player}" vs lot "${lotName}"`);
      if ((await hall.getAttribute("data-hall-status")) !== "PLAYER_PRESENTED") throw new Error("scene status not passed");
      const lotText = await page.locator("h2.text-5xl").first().locator("xpath=..").innerText();
      const role = await hall.getAttribute("data-hall-role");
      const country = await hall.getAttribute("data-hall-country");
      const base = await hall.getAttribute("data-hall-base");
      if (!role || !/^[A-Z_]+$/.test(role)) throw new Error(`scene role missing: ${role}`);
      if (country && !lotText.toUpperCase().includes(country.toUpperCase())) throw new Error(`scene country ${country} not on the lot card`);
      if (!base || Number(base) <= 0) throw new Error(`scene base price missing: ${base}`);
      const inv = JSON.parse((await hall.getAttribute("data-hall-inventory")) || "{}");
      console.log(`     inventory ${JSON.stringify(inv)}`);
      if (inv.auctioneer !== 1) throw new Error("auctioneer not in the scene");
      if (inv.seatingAreas !== 10) throw new Error(`expected 10 seating areas, got ${inv.seatingAreas}`);
      if (inv.representatives !== 20) throw new Error(`expected 20 representatives, got ${inv.representatives}`);
      if (!(inv.maxSeatOffset < 1.5)) throw new Error(`a representative is ${inv.maxSeatOffset} m from its table`);
      const assets = JSON.parse((await hall.getAttribute("data-hall-assets")) || "{}");
      if (assets.auctioneer !== "procedural" || assets.representative !== "procedural") throw new Error(`asset status ${JSON.stringify(assets)}`);
      await shot(page, "desktop-overview");
      const r = await renderedColours(page);
      console.log(`     desktop canvas ${r.width}x${r.height}, ${r.colours} colour buckets`);
      if (r.colours < 40) throw new Error(`canvas looks blank (${r.colours} colours)`);
      const glErrors = consoleErrors.slice(errorsBefore).filter((e) => /webgl|three|THREE/i.test(e));
      if (glErrors.length) throw new Error(`WebGL errors: ${glErrors.join(" | ")}`);
    });

    await step("3D-3. camera presets and a narrow phone viewport", async () => {
      await page.getByRole("button", { name: "Stage", exact: true }).click();
      await waitFor("the Stage preset", async () => (await page.getByRole("button", { name: "Stage", exact: true }).getAttribute("aria-pressed")) === "true", 5_000);
      await sleep(2500); // let the eased camera move settle before the screenshot
      await shot(page, "desktop-stage");
      await page.getByRole("button", { name: "Franchise floor" }).click();
      await sleep(2500);
      await shot(page, "desktop-floor");
      await page.getByRole("button", { name: "Hall overview" }).click();
      await page.setViewportSize({ width: 390, height: 844 });
      await waitFor("the canvas to resize", async () => (await page.locator("[data-hall-state=ready] canvas").boundingBox())?.width <= 390, 10_000);
      const r = await renderedColours(page);
      console.log(`     narrow canvas ${r.width}x${r.height}, ${r.colours} colour buckets`);
      if (r.colours < 40) throw new Error(`narrow canvas looks blank (${r.colours} colours)`);
      await sleep(2500);
      await shot(page, "mobile-overview");
      await page.setViewportSize({ width: 1280, height: 900 });
    });

    await step("3D-4. closing the hall leaves the 2D room working", async () => {
      await page.getByRole("button", { name: "Back to 2D only" }).click();
      if (await page.locator("canvas").count()) throw new Error("canvas still mounted after closing");
      await page.getByRole("button", { name: "Withdraw this player" }).click();
      await page.getByRole("button", { name: "Present next player" }).waitFor();
      await page.getByRole("button", { name: "Open 3D hall" }).waitFor();
    });

    await step("3D-4b. a model that fails to load falls back to procedural geometry", async () => {
      await page.evaluate(() => (window.__AG_HALL_ASSETS = { auctioneer: "/models/characters/missing-e2e.glb" }));
      await page.getByRole("button", { name: "Open 3D hall" }).click();
      const hall = page.getByRole("region", { name: "3D auction hall" });
      await page.locator("[data-hall-state=ready] canvas").waitFor({ timeout: 60_000 });
      await waitFor("the auctioneer fallback", async () => JSON.parse((await hall.getAttribute("data-hall-assets")) || "{}").auctioneer === "fallback", 20_000);
      const inv = JSON.parse((await hall.getAttribute("data-hall-inventory")) || "{}");
      if (inv.auctioneer !== 1) throw new Error("fallback auctioneer missing");
      if ((await renderedColours(page)).colours < 40) throw new Error("canvas blank after asset failure");
      await page.getByRole("button", { name: "Back to 2D only" }).click();
      await page.evaluate(() => delete window.__AG_HALL_ASSETS);
      await page.getByRole("button", { name: "Present next player" }).waitFor();
    });

    // Phase 7C: animations driven by real server events -------------------------------------
    const hall = page.getByRole("region", { name: "3D auction hall" });
    const cues = async () => JSON.parse((await hall.getAttribute("data-hall-cues")) || "[]");
    const feedText = (key) => page.locator(`[data-feed-key="${key}"]`).innerText();

    await step("7C-1. history plays no animation when the hall opens", async () => {
      await page.getByRole("button", { name: "Open 3D hall" }).click();
      await page.locator("[data-hall-state=ready] canvas").waitFor({ timeout: 60_000 });
      if ((await cues()).length) throw new Error(`stale cues on open: ${JSON.stringify(await cues())}`);
      if ((await hall.getAttribute("data-hall-effects")) !== "on") throw new Error("effects should default on for desktop");
    });

    await step("7C-2. presenting a new player plays the presentation once", async () => {
      await page.getByRole("button", { name: "Franchise floor" }).click();
      await page.getByRole("button", { name: "Present next player" }).click();
      await waitFor("the present cue", async () => (await cues()).some((c) => c.type === "present"), 15_000);
      await page.getByRole("button", { name: "Open bidding" }).click();
      const presents = (await cues()).filter((c) => c.type === "present");
      if (presents.length !== 1) throw new Error(`expected one present cue, got ${presents.length}`);
    });

    await step("7C-3. an accepted AI bid raises that franchise's paddle", async () => {
      await waitFor("an AI bid cue", async () => (await cues()).some((c) => c.type === "bid" && !c.human), 60_000);
      await shot(page, "anim-ai-paddle");
      const cue = (await cues()).find((c) => c.type === "bid" && !c.human);
      const text = await feedText(cue.key);
      if (!text.includes(cue.franchise)) throw new Error(`cue franchise ${cue.franchise} does not match feed entry "${text}"`);
      console.log(`     AI paddle: ${cue.franchise} for ${cue.key}`);
    });

    await step("7C-4. a rejected bid plays no paddle animation", async () => {
      const humanBefore = (await cues()).filter((c) => c.human).length;
      const status = await page.evaluate(async () => {
        const r = await fetch("/api/v1/auth/refresh", { method: "POST", headers: { "X-AG-CSRF": "1" } });
        const { access_token } = await r.json();
        const h = { Authorization: `Bearer ${access_token}`, "Content-Type": "application/json" };
        const id = location.pathname.split("/").pop();
        const s = await (await fetch(`/api/v1/auctions/${id}/state`, { headers: h })).json();
        const lot = s.current_lot;
        // Deliberately stale: version 0 never matches, so the server must reject it.
        const res = await fetch(`/api/v1/auctions/${id}/lots/${lot.lot_id}/bids`, {
          method: "POST",
          headers: h,
          body: JSON.stringify({ amount_paise: lot.next_bid_paise, expected_lot_version: 0, idempotency_key: crypto.randomUUID().replace(/-/g, "") }),
        });
        return res.status;
      });
      if (status < 400) throw new Error(`stale bid was not rejected (${status})`);
      await sleep(2000); // give any wrongly broadcast event time to arrive
      const humanAfter = (await cues()).filter((c) => c.human).length;
      if (humanAfter !== humanBefore) throw new Error("a rejected bid produced a paddle animation");
      console.log(`     stale bid rejected with HTTP ${status}; human paddle cues unchanged at ${humanAfter}`);
    });

    await step("7C-5. an accepted human bid raises your franchise's paddle", async () => {
      // AI franchises often bid first, so the server correctly rejects some attempts as stale.
      // Success is judged only by a server-confirmed human bid arriving in the feed.
      const mine = () => page.locator("[data-feed-key]", { hasText: "Your bid" }).count();
      await waitFor("a server-confirmed human bid", async () => {
        if (await mine()) return true;
        const bid = page.getByRole("button", { name: /^Bid ₹/ });
        if (await bid.isEnabled()) await bid.click();
        await sleep(400);
        return (await mine()) > 0;
      }, 60_000);
      await waitFor("the human paddle cue", async () => (await cues()).some((c) => c.type === "bid" && c.human), 10_000);
      await shot(page, "anim-human-paddle");
      const human = (await cues()).filter((c) => c.type === "bid" && c.human);
      if (human.some((c) => c.franchise !== "KKR")) throw new Error(`human paddle on the wrong franchise: ${JSON.stringify(human)}`);
      const rejected = (await page.getByText(/Bid of .* rejected/).count()) > 0;
      console.log(`     human paddle cues ${human.length} for KKR${rejected ? " (a stale attempt was correctly rejected first)" : ""}`);
    });
    await step("7C-6. the sold or unsold sequence follows the server result", async () => {
      await waitFor("the lot result", async () => ["SOLD", "UNSOLD"].includes(await hall.getAttribute("data-hall-status")), LONG);
      const status = await hall.getAttribute("data-hall-status");
      await waitFor("the result cue", async () => (await cues()).some((c) => c.type === status.toLowerCase()), 10_000);
      await sleep(900); // the banner pops in after the gavel strike lands
      await shot(page, "anim-result-floor");
      await page.getByRole("button", { name: "Stage", exact: true }).click();
      await sleep(2500);
      await shot(page, "anim-result-stage");
      const result = (await cues()).filter((c) => c.type === "sold" || c.type === "unsold");
      if (result.length !== 1) throw new Error(`expected one result cue, got ${JSON.stringify(result)}`);
      const pose = await hall.getAttribute("data-hall-pose");
      if (pose !== status.toLowerCase()) throw new Error(`auctioneer pose ${pose} for status ${status}`);
      if (status === "SOLD") {
        const leader = await hall.getAttribute("data-hall-leader");
        if (result[0].franchise !== leader) throw new Error(`sold cue for ${result[0].franchise} but winner is ${leader}`);
        const text = await feedText(result[0].key);
        if (!text.includes(`sold to ${leader}`)) throw new Error(`feed does not confirm the sale: "${text}"`);
      }
      console.log(`     result ${status}${result[0].franchise ? ` to ${result[0].franchise}` : ""}`);
    });

    await step("7C-7. no event animates twice", async () => {
      const all = await cues();
      const keys = all.map((c) => c.key);
      if (new Set(keys).size !== keys.length) throw new Error(`duplicate cue keys: ${keys.join(", ")}`);
      const bidKeys = new Set(all.filter((c) => c.type === "bid").map((c) => c.key));
      const feed = await feedKeys(page);
      for (const k of bidKeys) if (!feed.includes(k)) throw new Error(`cue ${k} has no accepted bid in the feed`);
      console.log(`     ${all.length} cues, all unique: ${all.map((c) => c.type).join(", ")}`);
    });

    await step("7C-8. a reconnect resynchronises without replaying animations", async () => {
      const before = (await cues()).length;
      const statusBefore = await hall.getAttribute("data-hall-status");
      stop(api);
      await statusBadge(page, "Reconnecting").waitFor({ timeout: 30_000 });
      api = startApi();
      await waitFor("the API to restart", apiUp, 180_000);
      await statusBadge(page, "Live").waitFor({ timeout: 60_000 });
      await statusBadge(page, "In sync").waitFor();
      await sleep(1500);
      const after = await cues();
      if (after.length !== before) throw new Error(`reconnect replayed animations: ${JSON.stringify(after.slice(before))}`);
      const status = await hall.getAttribute("data-hall-status");
      const pose = await hall.getAttribute("data-hall-pose");
      const expected = status === "SOLD" ? "sold" : status === "UNSOLD" ? "unsold" : status === "BIDDING_OPEN" ? "calling" : "idle";
      if (pose !== expected) throw new Error(`pose ${pose} after reconnect for status ${status}`);
      console.log(`     status ${statusBefore} -> ${status}, pose ${pose}, cues unchanged at ${after.length}`);
    });

    await step("7C-9. reduced motion and mobile turn effects off", async () => {
      await page.emulateMedia({ reducedMotion: "reduce" });
      await waitFor("reduced motion", async () => (await hall.getAttribute("data-hall-motion")) === "reduced", 5_000);
      if ((await hall.getAttribute("data-hall-effects")) !== "off") throw new Error("effects stay on with reduced motion");
      if (!(await page.getByRole("button", { name: "Effects off" }).isDisabled())) throw new Error("effects toggle should be locked");
      await page.emulateMedia({ reducedMotion: "no-preference" });
      await page.getByRole("button", { name: "Back to 2D only" }).click();
      await page.setViewportSize({ width: 390, height: 844 });
      await page.getByRole("button", { name: "Open 3D hall" }).click();
      await page.locator("[data-hall-state=ready] canvas").waitFor({ timeout: 60_000 });
      if ((await hall.getAttribute("data-hall-effects")) !== "off") throw new Error("effects should default off on mobile");
      await page.getByRole("button", { name: "Effects off" }).click();
      if ((await hall.getAttribute("data-hall-effects")) !== "on") throw new Error("mobile effects toggle did not turn on");
      await sleep(1500);
      await shot(page, "anim-mobile");
      if ((await renderedColours(page)).colours < 40) throw new Error("mobile canvas blank");
      await page.getByRole("button", { name: "Back to 2D only" }).click();
      await page.setViewportSize({ width: 1280, height: 900 });
      await page.getByRole("button", { name: "Present next player" }).waitFor();
    });

    await step("11a. withdraw a presented player (host)", async () => {
      await page.getByRole("button", { name: "Present next player" }).click();
      await page.getByRole("button", { name: "Withdraw this player" }).click();
      await page.getByText(/was withdrawn/).first().waitFor();
      await page.getByRole("button", { name: "Present next player" }).waitFor();
    });

    await step("7. receive live AI bids", async () => {
      await page.getByRole("button", { name: "Present next player" }).click();
      await page.getByRole("button", { name: "Open bidding" }).click();
      await page.getByText("AI bid").first().waitFor({ timeout: 60_000 });
    });

    await step("8. place a human bid", async () => {
      // AI franchises raise between our read and our click, so a stale-state rejection is
      // possible and is a correct server answer. Retry until one bid is accepted.
      await waitFor("an accepted human bid", async () => {
        const bid = page.getByRole("button", { name: /^Bid ₹/ });
        if (!(await bid.isEnabled())) return false;
        await bid.click();
        await page.getByText(/Bid of .* (accepted|rejected)/).first().waitFor();
        return (await page.getByText(/Bid of .* accepted/).count()) > 0;
      }, 60_000);
      await page.getByText("Your bid").first().waitFor();
    });

    await step("9. bid history survives a page refresh", async () => {
      const before = await feedKeys(page);
      await page.reload();
      await statusBadge(page, "In sync").waitFor();
      await page.getByText("Your bid").first().waitFor();
      const after = await feedKeys(page);
      const missing = before.filter((k) => k.startsWith("bid:") && !after.includes(k));
      if (missing.length) throw new Error(`history lost ${missing.length} bids`);
      if (new Set(after).size !== after.length) throw new Error("duplicate feed entries");
    });

    await step("10. disconnect and reconnect", async () => {
      stop(api);
      await statusBadge(page, "Reconnecting").waitFor({ timeout: 30_000 });
      await page.getByText(/Connection lost/).waitFor();
      api = startApi();
      await waitFor("the API to restart", apiUp, 180_000);
      await statusBadge(page, "Live").waitFor({ timeout: 60_000 });
      await statusBadge(page, "In sync").waitFor();
    });

    await step("lot closes on the server clock", async () => {
      await page.getByRole("button", { name: "Present next player" }).waitFor({ timeout: LONG });
      const text = await page.getByRole("list", { name: "Bid history" }).innerText();
      if (!/sold to|went unsold/.test(text)) throw new Error("no sale or unsold notice in history");
    });

    await step("privacy: no AI internals in auction state", async () => {
      const leaked = await page.evaluate(async () => {
        const r = await fetch("/api/v1/auth/refresh", { method: "POST", headers: { "X-AG-CSRF": "1" } });
        const { access_token } = await r.json();
        const id = location.pathname.split("/").pop();
        const h = { Authorization: `Bearer ${access_token}` };
        const bodies = await Promise.all(
          ["state", "bids", "events"].map((p) => fetch(`/api/v1/auctions/${id}/${p}`, { headers: h }).then((x) => x.text())),
        );
        return bodies.some((b) => /max_justified|valuation|reason_codes/.test(b));
      });
      if (leaked) throw new Error("confidential CFAI fields found");
    });

    // Phase 7A: the optional 3D hall ------------------------------------------------------
    await step("3D-5. without WebGL the 2D room is shown instead", async () => {
      // A separate sign-in: sharing the refresh cookie would trip refresh-token rotation.
      const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
      await ctx.addInitScript(() => {
        const original = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext = function (id, ...rest) {
          return /webgl/i.test(id) ? null : original.call(this, id, ...rest);
        };
      });
      const p2 = await ctx.newPage();
      try {
        await p2.goto(`${WEB}/login`);
        await p2.getByLabel("Email").fill(email);
        await p2.getByLabel("Password").fill(password);
        await p2.getByRole("main").getByRole("button").first().click();
        await p2.getByRole("link", { name: "Solo auction" }).waitFor();
        await p2.goto(roomUrl);
        await p2.getByRole("button", { name: "Open 3D hall" }).click();
        await p2.getByText(/could not start WebGL/).waitFor();
        if (await p2.locator("canvas").count()) throw new Error("canvas mounted without WebGL");
        await p2.getByRole("button", { name: "Present next player" }).waitFor();
        await p2.getByRole("heading", { name: "Bid history" }).waitFor();
      } finally {
        await ctx.close();
      }
    });

    await step("12. complete the auction and view results", async () => {
      // Test shortcut: withdraw the remaining queued players through the existing host
      // endpoints so the test does not have to play all 369 lots on the server clock.
      const drained = await page.evaluate(async () => {
        const r = await fetch("/api/v1/auth/refresh", { method: "POST", headers: { "X-AG-CSRF": "1" } });
        const { access_token } = await r.json();
        const h = { Authorization: `Bearer ${access_token}`, "Content-Type": "application/json" };
        const id = location.pathname.split("/").pop();
        let n = 0;
        for (;;) {
          const p = await fetch(`/api/v1/auctions/${id}/lots/present`, { method: "POST", headers: h });
          if (!p.ok) return { n, code: (await p.json()).error?.code };
          const s = await p.json();
          const w = await fetch(`/api/v1/auctions/${id}/lots/${s.current_lot.lot_id}/withdraw`, { method: "POST", headers: h });
          if (!w.ok) return { n, code: (await w.json()).error?.code };
          n++;
        }
      });
      if (drained.code !== "NO_LOTS_REMAINING") throw new Error(`drain stopped with ${drained.code}`);
      await page.reload();
      await page.getByRole("button", { name: "Finish auction" }).click();
      await page.getByText(/Auction complete\./).waitFor();
      await page.getByText("Your franchise").waitFor();
      const sold = await page.getByText(/Bought here \(\d+\)/i).allInnerTexts();
      if (sold.length !== 10) throw new Error(`expected 10 franchise result cards, got ${sold.length}`);
    });

    await step("11b. cancel a second auction (host, confirmed)", async () => {
      await page.goto(`${WEB}/solo`);
      const season = page.getByRole("button", { name: /^2026/ });
      await waitFor("2026 to become selectable", () => season.isEnabled(), 30_000);
      await season.click();
      await page.getByRole("button", { name: /^MI/ }).click();
      await page.getByRole("checkbox").check();
      await page.getByRole("button", { name: "Create Solo auction" }).click();
      await page.waitForURL(/\/solo\/[0-9a-f-]{36}$/);
      if (page.url() === roomUrl) throw new Error("expected a new auction");
      await page.getByRole("button", { name: "Cancel auction" }).click();
      await page.getByText(/This auction was cancelled/).waitFor();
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
