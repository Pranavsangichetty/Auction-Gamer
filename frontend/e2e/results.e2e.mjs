/**
 * Results dashboard browser test (Phase 9B).
 *
 * Runs the real stack the same way as rooms.e2e.mjs: the API on the isolated TEST database
 * (backend/scripts/e2e_server.py), the Next.js app on its own port and headless Microsoft Edge.
 * A real Solo auction is driven through the API, then the dashboard is checked against the
 * actual final-results response. To avoid playing every lot, still-queued lots are marked
 * WITHDRAWN on the TEST database, as the backend completion tests do.
 * Usage: npm run test:e2e:results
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
const PRESET = "IPL_2026_SIM_ASSUMPTIONS_V1";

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
  const email = `e2e-${label}-${Date.now()}@example.com`;
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.getByRole("button", { name: /claim your franchise seat/i }).click();
  await page.waitForURL("**/war-room");
  emails.set(page, email);
  return page;
}

const emails = new Map();
const tokens = new Map();

/**
 * An authenticated API call for the page's user, made from Node with a separate session.
 *
 * Refresh tokens rotate on every use and reuse ends the whole session family. Refreshing with
 * the page's own cookie from the test therefore raced the app's refresh after reload(), which
 * either ended the session (a /login redirect) or left the page on "Checking your credentials".
 * The test now signs in once per user with its own session and never touches the page cookie.
 */
async function api(page, method, apiPath, body) {
  const headers = { "Content-Type": "application/json", Origin: WEB, "X-AG-CSRF": "1" };
  if (!tokens.has(page)) {
    const login = await fetch(`${WEB}/api/v1/auth/login`, {
      method: "POST",
      headers,
      body: JSON.stringify({ email: emails.get(page), password: PASSWORD }),
    });
    if (!login.ok) throw new Error(`test API sign-in failed with ${login.status}`);
    tokens.set(page, (await login.json()).access_token);
  }
  const res = await fetch(`${WEB}/api/v1${apiPath}`, {
    method,
    headers: { ...headers, Authorization: `Bearer ${tokens.get(page)}` },
    body: body ? JSON.stringify(body) : undefined,
  });
  return { status: res.status, body: await res.json().catch(() => null) };
}

async function ok(page, method, apiPath, body) {
  const r = await api(page, method, apiPath, body);
  if (r.status >= 300) throw new Error(`${method} ${apiPath} returned ${r.status}: ${JSON.stringify(r.body)}`);
  return r.body;
}

async function newSolo(page, name) {
  const s = await ok(page, "POST", "/auctions/solo", { name, franchise_code: "MI", assumption_preset: PRESET });
  const id = s.auction.id;
  await ok(page, "POST", `/auctions/${id}/lock`);
  await ok(page, "POST", `/auctions/${id}/start`);
  return id;
}

/** Withdraw every still-queued lot of one auction on the TEST database only. */
function withdrawQueued(id) {
  const code = [
    "import sys",
    "from sqlalchemy import create_engine, text",
    "from app.core.config import Settings",
    "url = Settings().test_database_url.get_secret_value()",
    "e = create_engine(url)",
    "with e.begin() as c: c.execute(text(\"UPDATE auction_lots SET status = 'WITHDRAWN' WHERE auction_id = :a AND status = 'QUEUED'\"), {'a': sys.argv[1]})",
  ].join("\n");
  const r = spawnSync(PYTHON, ["-c", code, id], { cwd: BACKEND, encoding: "utf8" });
  if (r.status !== 0) throw new Error(`withdraw helper failed: ${r.stderr}`);
}

async function main() {
  start("api", PYTHON, ["-m", "scripts.e2e_server", "--port", String(API_PORT), "--origin", WEB], { cwd: BACKEND });
  await waitFor("the API on the test database", async () => (await fetch(`http://127.0.0.1:${API_PORT}/api/v1/health`)).ok, 180_000);
  start("web", "npx", ["next", "dev", "-p", String(WEB_PORT)], {
    cwd: FRONTEND,
    env: { ...process.env, API_ORIGIN: `http://127.0.0.1:${API_PORT}`, NEXT_TELEMETRY_DISABLED: "1" },
  });
  await waitFor("the web app", async () => (await fetch(`${WEB}/login`)).ok, 180_000);
  const browser = await chromium.launch({ channel: "msedge", headless: !process.env.E2E_HEADED });

  try {
    let host, outsider, done, live, final;

    await step("X1. the host signs up", async () => {
      host = await signUp(browser, "rhost");
    });

    await step("X2. a Solo auction is played and completed through the real API", async () => {
      done = await newSolo(host, "Results E2E");
      const presented = await ok(host, "POST", `/auctions/${done}/lots/present`);
      const lot = (await ok(host, "POST", `/auctions/${done}/lots/${presented.current_lot.lot_id}/open`)).current_lot;
      // AI seats bid live on this server, so re-read the lot and retry until one human bid lands.
      for (let i = 0; i < 8; i++) {
        const cur = (await ok(host, "GET", `/auctions/${done}/state`)).current_lot;
        if (!cur || cur.status !== "BIDDING") break;
        const r = await api(host, "POST", `/auctions/${done}/lots/${lot.lot_id}/bids`, {
          amount_paise: cur.next_bid_paise,
          expected_lot_version: cur.version,
          idempotency_key: `e2e${Date.now()}${i}`,
        });
        if (r.status === 201) break;
      }
      // Sell to whoever leads now. The server clock may already have sold it, which is fine.
      const sell = await api(host, "POST", `/auctions/${done}/lots/${lot.lot_id}/sell`);
      if (sell.status >= 300 && (await ok(host, "GET", `/auctions/${done}/state`)).auction.status === "BIDDING_OPEN") {
        throw new Error(`sell failed: ${JSON.stringify(sell.body)}`);
      }
      const next = await ok(host, "POST", `/auctions/${done}/lots/present`);
      await ok(host, "POST", `/auctions/${done}/lots/${next.current_lot.lot_id}/withdraw`);
      withdrawQueued(done);
      await ok(host, "POST", `/auctions/${done}/complete`);
      final = await ok(host, "GET", `/auctions/${done}/final-results`);
      if (final.summary.players_sold !== 1) throw new Error(`expected one sale, got ${final.summary.players_sold}`);
    });

    await step("X3. the completed room links to the dashboard", async () => {
      await host.goto(`${WEB}/solo/${done}`);
      await host.getByRole("link", { name: "View full results and squads" }).click();
      await host.waitForURL(`**/auctions/${done}/results`);
      await host.locator('[data-results-state="ready"]').waitFor();
      // The squad viewer opens on the viewer's own franchise.
      await host.locator('[data-squad="MI"]').waitFor();
      await host.getByText("Your franchise").waitFor();
    });

    await step("X4. the summary matches the backend response", async () => {
      const s = final.summary;
      await host.getByText(`IPL ${s.season_year} · Solo · Final results`).waitFor();
      await host.getByRole("heading", { name: "Results E2E" }).waitFor();
      const tile = async (label) => (await host.getByText(label, { exact: true }).first().locator("..").innerText()).split(/\n+/)[1];
      const expected = { Sold: s.players_sold, Unsold: s.players_unsold, Withdrawn: s.players_withdrawn, "Never presented": s.players_not_presented };
      for (const [label, value] of Object.entries(expected)) {
        const shown = await tile(label);
        if (Number(shown) !== value) throw new Error(`${label} shows ${shown}, API says ${value}`);
      }
      if ((await host.locator('[role="tab"][data-franchise]').count()) !== 10) throw new Error("expected ten franchises");
      await host.getByText("These outcomes come from this simulated game").waitFor();
      await shot(host, "results-dashboard");
    });

    await step("X5. selecting a franchise shows its squad and validation", async () => {
      const buyer = final.players.find((p) => p.outcome === "SOLD");
      const f = final.franchises.find((x) => x.franchise_code === buyer.franchise_code);
      await host.locator(`[role="tab"][data-franchise="${f.franchise_code}"]`).click();
      const squad = host.locator(`[data-squad="${f.franchise_code}"]`).locator("..");
      await squad.getByRole("heading", { name: f.franchise_name }).waitFor();
      await squad.getByText(`Bought at this auction (${f.purchased_players.length})`).waitFor();
      await squad.getByRole("cell", { name: new RegExp(buyer.player_name) }).first().waitFor();
      await host.locator(`[data-validation="${f.validation.status}"]`).waitFor();
      for (const status of ["PASS", "FAIL", "UNAVAILABLE"]) {
        const expected = f.validation.checks.filter((c) => c.status === status).length;
        const group = host.locator(`[data-check-group="${status}"] li`);
        if ((await group.count()) !== expected) throw new Error(`${status} shows ${await group.count()}, API says ${expected}`);
      }
      await host.getByText("Rule unavailable for this season").waitFor();
      await shot(host, "results-squad-viewer");
    });

    await step("X6. player outcomes list each category once", async () => {
      await host.locator('[data-outcome="SOLD"]').click();
      const sold = host.locator('[data-outcome-table="SOLD"] tbody tr');
      if ((await sold.count()) !== final.summary.players_sold) throw new Error("sold rows do not match");
      await host.locator('[data-outcome="WITHDRAWN"]').click();
      await host.locator('[data-outcome-table="WITHDRAWN"]').waitFor();
      await host.getByText(/Showing the first 200 of/).waitFor();
      await host.getByLabel("Search players").fill(final.players.find((p) => p.outcome === "WITHDRAWN").player_name);
      if ((await host.locator('[data-outcome-table="WITHDRAWN"] tbody tr').count()) < 1) throw new Error("search found nothing");
    });

    await step("X7. a live and then cancelled auction never shows final results", async () => {
      live = await newSolo(host, "Results Live E2E");
      await host.goto(`${WEB}/auctions/${live}/results`);
      await host.locator('[data-results-state="not_final"]').waitFor();
      await host.getByText("Results are not final yet").waitFor();
      await ok(host, "POST", `/auctions/${live}/cancel`);
      await host.reload();
      await host.locator('[data-results-state="cancelled"]').waitFor();
      if (await host.locator('[data-results-state="ready"]').count()) throw new Error("cancelled auction showed a dashboard");
      await shot(host, "results-cancelled");
    });

    await step("X8. a non-member cannot see another user's results", async () => {
      const t0 = Date.now();
      // A fresh account signed up now: an idle background page sometimes stalled its sign-in check.
      outsider = await signUp(browser, "routsider");
      await outsider.goto(`${WEB}/auctions/${done}/results`);
      // The idle outsider page may first wait on a dev-server compile and a session refresh.
      await outsider.locator('[data-results-state="not_found"]').waitFor({ timeout: 90_000 });
      console.log(`     outsider page settled after ${Date.now() - t0} ms`);
      if (await outsider.getByText("Results E2E").count()) throw new Error("results leaked to a non-member");
    });

    await step("X9. the dashboard fits a phone screen", async () => {
      await host.setViewportSize({ width: 390, height: 844 });
      await host.goto(`${WEB}/auctions/${done}/results`);
      await host.locator('[data-results-state="ready"]').waitFor();
      const overflow = await host.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (overflow > 1) throw new Error(`page overflows the phone width by ${overflow}px`);
      await shot(host, "results-mobile");
      await host.setViewportSize({ width: 1280, height: 900 });
    });

    let tournamentUrl;
    await step("T1. the host creates a tournament from the results dashboard", async () => {
      await host.getByRole("button", { name: "Create tournament" }).click();
      await host.waitForURL(/\/tournaments\/[0-9a-f-]{36}$/);
      tournamentUrl = host.url();
      await host.locator('[data-tournament-state="DRAFT"]').waitFor();
      await host.getByText("Fixtures are generated by the game, not a real IPL schedule").waitFor();
      if ((await host.locator("[data-standing]").count()) !== 10) throw new Error("expected ten standings rows");
      await host.getByText("No fixtures yet").waitFor();
    });

    await step("T2. generating and starting gives 90 fixtures and a result updates the table", async () => {
      await host.getByRole("button", { name: "Generate fixtures" }).click();
      await host.locator('[data-tournament-state="READY"]').waitFor();
      if ((await host.locator("[data-fixture]").count()) !== 90) throw new Error("expected 90 fixtures");
      await host.getByRole("button", { name: "Start tournament" }).click();
      await host.locator('[data-tournament-state="IN_PROGRESS"]').waitFor();
      const first = host.locator('[data-fixture="1"]');
      const winner = (await first.getByRole("button", { name: / won$/ }).first().innerText()).replace(" won", "");
      await first.getByRole("button", { name: `${winner} won` }).click();
      await waitFor("the result to record", async () => (await first.getAttribute("data-fixture-status")) === "COMPLETED", 15_000);
      const row = host.locator(`[data-standing="${winner}"]`);
      const cells = (await row.locator("td").allInnerTexts()).map((c) => c.trim());
      if (cells[0] !== "1" || cells[3] !== "1" || cells.at(-1) !== "2") throw new Error(`unexpected standings row ${cells.join("|")}`);
      if ((await row.locator("td").nth(6).innerText()).trim() !== "—") throw new Error("NRR must stay unavailable without scores");
      await shot(host, "tournament-in-progress");
    });

    await step("T3. a reload keeps the tournament and the auction results are unchanged", async () => {
      await host.reload();
      await waitFor("the reloaded tournament", async () => (await host.locator('[data-tournament-state="IN_PROGRESS"]').count()) === 1, 30_000);
      if ((await host.locator('[data-fixture-status="COMPLETED"]').count()) !== 1) throw new Error("result lost or duplicated");
      const after = await ok(host, "GET", `/auctions/${done}/final-results`);
      if (JSON.stringify(after) !== JSON.stringify(final)) throw new Error("auction results changed after the tournament");
      const again = await api(host, "POST", `/auctions/${done}/tournament`);
      if (again.status !== 200 || !tournamentUrl.endsWith(again.body.tournament.id)) throw new Error("a repeat create made a new tournament");
      await host.goto(`${WEB}/auctions/${done}/results`);
      await waitFor("the View tournament link", async () => (await host.locator('[data-tournament-entry="exists"]').count()) === 1, 30_000);
    });

    await step("T4. a non-member cannot open the tournament", async () => {
      await outsider.goto(tournamentUrl);
      await outsider.locator('[data-tournament-state="not_found"]').waitFor({ timeout: 90_000 });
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
