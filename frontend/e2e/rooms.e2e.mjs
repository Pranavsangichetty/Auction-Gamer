/**
 * Hybrid and Multiplayer lobby browser test (Phase 8B).
 *
 * Runs the real stack the same way as solo.e2e.mjs: the API on the isolated TEST database
 * (backend/scripts/e2e_server.py), the Next.js app on its own port and the installed Microsoft
 * Edge driven headless. Three users in separate browser contexts exercise the lobby together.
 * Every wait is on a visible condition. Usage: npm run test:e2e:rooms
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
const ARTIFACTS = path.join(HERE, "artifacts");
const PASSWORD = "Gavel-Strike-Paddle-42";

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
const apiUp = async () => (await fetch(`http://127.0.0.1:${API_PORT}/api/v1/health`)).ok;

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
      console.log(`--- ${label} at ${p.url()} ---\n${text.slice(0, 1500)}`);
    }
    throw err;
  }
}

const badge = (page, text) => page.getByRole("main").getByText(text, { exact: true }).first();
const seatState = (page, code) => page.locator(`[data-seat="${code}"]`).getAttribute("data-seat-state");
const count = async (page, kind) => Number((await page.locator(`[data-count="${kind}"]`).innerText()).match(/^\d+/)[0]);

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
  const email = `e2e-${label}-${Date.now()}@example.com`;
  await page.goto(`${WEB}/register`);
  await page.getByLabel("Owner name").fill(`E2E ${label}`);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.getByRole("button", { name: /claim your franchise seat/i }).click();
  await page.waitForURL("**/war-room");
  return page;
}

async function createRoom(page, label) {
  const season = page.getByRole("button", { name: /^2026/ });
  await waitFor("2026 to become selectable", () => season.isEnabled(), 30_000);
  await season.click();
  await page.getByRole("button", { name: /^CSK/ }).click();
  const create = page.getByRole("button", { name: label });
  if (await create.isEnabled()) throw new Error("Create must wait for the assumptions acknowledgement");
  await page.getByRole("checkbox").check();
  await create.dblclick(); // a double click must still create only one room
  await page.waitForURL(/\/rooms\/[0-9a-f-]{36}$/);
  await badge(page, "Live").waitFor();
}

async function myAuctionCount(page) {
  return page.evaluate(async () => {
    const r = await fetch("/api/v1/auth/refresh", { method: "POST", headers: { "X-AG-CSRF": "1" } });
    const { access_token } = await r.json();
    const list = await (await fetch("/api/v1/auctions", { headers: { Authorization: `Bearer ${access_token}` } })).json();
    return (list.auctions ?? list).length;
  });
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
    let host, guest, third, code, roomUrl;

    await step("R1. three users sign up", async () => {
      host = await signUp(browser, "host");
      guest = await signUp(browser, "guest");
      third = await signUp(browser, "third");
    });

    await step("R2. mode selection offers Solo, Hybrid and Multiplayer", async () => {
      await host.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Play", exact: true }).click();
      for (const t of ["Solo Auction", "Hybrid Auction", "Multiplayer Auction"]) await host.getByRole("heading", { name: t }).waitFor();
      for (const l of ["Play Solo", "Create Hybrid room", "Create Multiplayer room", "Join existing room"]) await host.getByRole("link", { name: l }).waitFor();
      await host.getByRole("link", { name: "Create Hybrid room" }).click();
      await host.getByRole("heading", { name: /take your seat/i }).waitFor();
      for (const y of ["2022", "2023", "2024", "2025", "2027"]) {
        const b = host.getByRole("button", { name: new RegExp(`^${y}`) });
        if ((await b.count()) && (await b.isEnabled())) throw new Error(`${y} should not be playable`);
      }
    });

    await step("R3. the host creates one Hybrid room and sees its code", async () => {
      await createRoom(host, "Create Hybrid room");
      roomUrl = host.url();
      code = await host.locator("[data-room-code]").getAttribute("data-room-code");
      if (!/^[A-Z0-9]{4,16}$/.test(code)) throw new Error(`bad room code ${code}`);
      if ((await myAuctionCount(host)) !== 1) throw new Error("a double click created more than one room");
      await host.getByRole("button", { name: "Copy code" }).waitFor();
      await host.getByRole("button", { name: "Share invite" }).waitFor();
      if ((await host.locator("[data-seat]").count()) !== 10) throw new Error("expected ten seats");
      if ((await seatState(host, "CSK")) !== "you") throw new Error("host seat not marked as yours");
      if ((await count(host, "humans")) !== 1 || (await count(host, "ai")) !== 0 || (await count(host, "empty")) !== 9) throw new Error("wrong counts");
      if (!(await host.getByRole("button", { name: "Lock room and fill AI seats" }).isDisabled())) throw new Error("lock should wait for 2 humans");
      await host.getByText("Needs at least 2 humans (1 joined)").waitFor();
      await shot(host, "lobby-host-hybrid");
    });

    await step("R4. join validates codes and shows backend errors", async () => {
      await guest.goto(`${WEB}/rooms/join`);
      await guest.getByRole("button", { name: "Find room" }).click();
      await guest.getByText("Enter the room code you were given").waitFor();
      await guest.getByLabel("Room code").fill("AB-1");
      await guest.getByRole("button", { name: "Find room" }).click();
      await guest.getByText("Room codes use letters and numbers only").waitFor();
      await guest.getByLabel("Room code").fill("ZZZZ9999");
      await guest.getByRole("button", { name: "Find room" }).click();
      await guest.getByText(/No room matches that code/).waitFor();
    });

    await step("R5. the guest joins an open seat and occupied seats are protected", async () => {
      await guest.getByLabel("Room code").fill(code.toLowerCase());
      await guest.getByRole("button", { name: "Find room" }).click();
      await guest.getByRole("heading", { name: "My Hybrid room" }).waitFor();
      if (!(await guest.getByRole("button", { name: /^CSK/ }).isDisabled())) throw new Error("the host's seat must not be selectable");
      await guest.getByRole("button", { name: /^DC/ }).click();
      await guest.getByRole("button", { name: "Join as DC" }).click();
      await guest.waitForURL(roomUrl);
      await waitFor("the guest seat", async () => (await seatState(guest, "DC")) === "you", 30_000);
      if (await guest.locator("[data-room-code]").count()) throw new Error("only the host sees the room code");
      if (await guest.getByRole("button", { name: /Lock room/ }).count()) throw new Error("guest must not see host controls");
    });

    await step("R6. the host lobby updates live over the WebSocket", async () => {
      const t0 = Date.now();
      await waitFor("the guest to appear for the host", async () => (await seatState(host, "DC")) === "human", 15_000);
      console.log(`     guest seat appeared for the host after ${Date.now() - t0} ms`);
      if ((await count(host, "humans")) !== 2) throw new Error("host count not updated");
      const dc = await host.locator('[data-seat="DC"]').innerText();
      if (!dc.includes("E2E guest")) throw new Error(`host does not see the guest's name on DC: ${dc}`);
      await waitFor("lock to enable", () => host.getByRole("button", { name: "Lock room and fill AI seats" }).isEnabled(), 10_000);
      if ((await host.locator("[data-seat]").count()) !== 10) throw new Error("seat rendered twice");
    });

    await step("R7. a third user sees both taken seats and picks an open one", async () => {
      await third.goto(`${WEB}/rooms/join?code=${code}`);
      await third.getByRole("heading", { name: "My Hybrid room" }).waitFor();
      for (const c of ["CSK", "DC"]) if (!(await third.getByRole("button", { name: new RegExp(`^${c}`) }).isDisabled())) throw new Error(`${c} should be taken`);
      await third.getByRole("button", { name: /^MI/ }).click();
    });

    await step("R8. a reconnect resynchronises the lobby without duplicates", async () => {
      stop(api);
      await badge(host, "Reconnecting").waitFor({ timeout: 30_000 });
      api = startApi();
      await waitFor("the API to restart", apiUp, 180_000);
      await badge(host, "Live").waitFor({ timeout: 60_000 });
      if ((await host.locator("[data-seat]").count()) !== 10) throw new Error("seats duplicated after reconnect");
      if ((await seatState(host, "DC")) !== "human" || (await count(host, "humans")) !== 2) throw new Error("lobby state lost");
    });

    await step("R9. locking fills AI seats and closes the room to late joiners", async () => {
      await host.getByRole("button", { name: "Lock room and fill AI seats" }).click();
      await host.getByRole("button", { name: "Start auction" }).waitFor();
      await waitFor("AI seats", async () => (await count(host, "ai")) === 8, 15_000);
      if ((await seatState(host, "CSK")) !== "you" || (await seatState(host, "DC")) !== "human") throw new Error("AI replaced a human");
      await host.getByText(/^AI · /).first().waitFor(); // the host sees each AI personality
      await waitFor("the guest lobby to lock", async () => (await count(guest, "ai")) === 8, 15_000);
      await guest.getByText("Locked. Waiting for the host to start the auction.").waitFor();
      await third.getByRole("button", { name: "Join as MI" }).click();
      await third.getByText(/AUCTION_LOCKED|locked or started|Seats are locked/).first().waitFor();
      await shot(host, "lobby-host-locked");
    });

    await step("R10. starting moves everyone into the auction room", async () => {
      await host.getByRole("button", { name: "Start auction" }).click();
      await host.getByRole("button", { name: "Present next player" }).waitFor();
      await guest.getByRole("heading", { name: "Your paddle" }).waitFor({ timeout: 30_000 });
    });

    await step("R11. Multiplayer needs ten humans and never offers AI", async () => {
      await host.goto(`${WEB}/rooms/new?mode=MULTIPLAYER`);
      await createRoom(host, "Create Multiplayer room");
      if (!(await host.getByRole("button", { name: "Lock room" }).isDisabled())) throw new Error("lock must wait for ten humans");
      await host.getByText("Waiting for 9 more humans").first().waitFor();
      await host.getByText("9 of 10 seats still open").waitFor();
      if (await host.getByText(/AI fills|AI takes/).count()) throw new Error("Multiplayer must not mention AI filling");
      if ((await host.locator('[data-seat-state="empty"]').count()) !== 9) throw new Error("expected nine open seats");
    });

    await step("R12. mobile layout fits a phone screen", async () => {
      await host.setViewportSize({ width: 390, height: 844 });
      await host.getByRole("button", { name: "Lock room" }).waitFor();
      const overflow = await host.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (overflow > 1) throw new Error(`page overflows the phone width by ${overflow}px`);
      const clipped = await host.$$eval("[data-seat]", (els) => els.filter((e) => e.scrollWidth > e.clientWidth + 1).map((e) => e.dataset.seat));
      if (clipped.length) throw new Error(`seat cards overflow on mobile: ${clipped.join(", ")}`);
      await shot(host, "lobby-mobile-multiplayer");
      await host.setViewportSize({ width: 1280, height: 900 });
      await host.getByRole("button", { name: "Cancel room" }).click();
      await host.getByText(/This auction was cancelled/).waitFor();
    });

    await step("R13. Solo still creates a ready Solo auction", async () => {
      await guest.goto(`${WEB}/solo`);
      const season = guest.getByRole("button", { name: /^2026/ });
      await waitFor("2026 to become selectable", () => season.isEnabled(), 30_000);
      await season.click();
      await guest.getByRole("button", { name: /^RR/ }).click();
      await guest.getByRole("checkbox").check();
      await guest.getByRole("button", { name: "Create Solo auction" }).click();
      await guest.waitForURL(/\/solo\/[0-9a-f-]{36}$/);
      await guest.getByRole("heading", { name: "The ten franchises" }).waitFor();
      await guest.getByRole("button", { name: "Lock auction" }).waitFor();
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
