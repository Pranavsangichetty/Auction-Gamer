/**
 * Analytics dashboard browser test (Phase 11D).
 *
 * The API runs on the isolated TEST database with SNOWFLAKE_ENABLED=false, so the real
 * "not configured" path is exercised end to end and no test ever reaches Snowflake.
 * The ready, unavailable and not-synced states are then rendered from analytics responses
 * intercepted in the browser. The ready response is a recording of the real CFAI views for
 * one synced auction (e2e/fixtures/analytics-live.json), not invented sample data.
 * Usage: npm run test:e2e:analytics
 */
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, readFileSync } from "node:fs";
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
const LIVE = JSON.parse(readFileSync(path.join(HERE, "fixtures", "analytics-live.json"), "utf8"));
const AID = LIVE.dashboard.auction_id;

const children = [];
const results = [];

function start(cmd, args, opts) {
  const child = spawn(cmd, args, { ...opts, stdio: ["ignore", "pipe", "pipe"], shell: process.platform === "win32" && cmd === "npx" });
  child.output = "";
  child.stdout.on("data", (d) => (child.output += d));
  child.stderr.on("data", (d) => (child.output += d));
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

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

let page;
async function step(name, fn) {
  const t = Date.now();
  try {
    await fn();
    results.push(name);
    console.log(`ok   ${name} (${Date.now() - t} ms)`);
  } catch (err) {
    console.log(`FAIL ${name}: ${err.message}`);
    const text = await page?.locator("main").innerText().catch(() => "(no page text)");
    console.log(`--- at ${page?.url()} ---\n${(text ?? "").slice(0, 1500)}`);
    throw err;
  }
}

async function shot(name) {
  mkdirSync(ARTIFACTS, { recursive: true });
  await page.screenshot({ path: path.join(ARTIFACTS, `${name}.png`), fullPage: true });
}

const json = (body, status = 200) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
const apiError = (status, code, message) => json({ error: { code, message } }, status);

/** Serve analytics from the recording, or an error for one endpoint. */
async function intercept({ dashboard, insight } = {}) {
  await page.unroute("**/api/v1/analytics/**");
  await page.route("**/api/v1/analytics/**", (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname.replace("/api/v1/analytics", "");
    if (p === "/status") return route.fulfill(json(LIVE.status));
    if (p === "/auctions") return route.fulfill(json(LIVE.auctions));
    if (p === `/auctions/${AID}`) return route.fulfill(dashboard ?? json(LIVE.dashboard));
    if (p === `/auctions/${AID}/insights`) {
      const q = JSON.parse(route.request().postData() ?? "{}").question_id;
      return route.fulfill(insight ?? json(LIVE.insights[q]));
    }
    return route.fulfill(apiError(404, "NOT_FOUND", "Resource not found"));
  });
}

async function state(expected) {
  await page.waitForSelector(`[data-analytics-state="${expected}"]`, { timeout: 30_000 });
}

async function main() {
  start(PYTHON, ["-m", "scripts.e2e_server", "--port", String(API_PORT), "--origin", WEB], {
    cwd: BACKEND,
    env: { ...process.env, SNOWFLAKE_ENABLED: "false" },
  });
  await waitFor("the API on the test database", async () => (await fetch(`http://127.0.0.1:${API_PORT}/api/v1/health`)).ok, 180_000);
  start("npx", ["next", "dev", "-p", String(WEB_PORT)], {
    cwd: FRONTEND,
    env: { ...process.env, API_ORIGIN: `http://127.0.0.1:${API_PORT}`, NEXT_TELEMETRY_DISABLED: "1" },
  });
  await waitFor("the web app", async () => (await fetch(`${WEB}/login`)).ok, 180_000);
  const browser = await chromium.launch({ channel: "msedge", headless: !process.env.E2E_HEADED });

  try {
    const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    page = await ctx.newPage();
    page.setDefaultTimeout(30_000);

    await step("A1 analytics requires sign in", async () => {
      await page.goto(`${WEB}/analytics`);
      await page.waitForURL("**/login**");
    });

    await step("A2 registered user sees the Analytics link", async () => {
      await page.goto(`${WEB}/register`);
      await page.getByLabel("Owner name").fill("E2E Analyst");
      await page.getByLabel("Email").fill(`e2e-analytics-${Date.now()}@example.com`);
      await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
      await page.getByLabel("Confirm password").fill(PASSWORD);
      await page.getByRole("button", { name: /claim your franchise seat/i }).click();
      await page.waitForURL("**/war-room");
      await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Analytics" }).click();
      await page.waitForURL("**/analytics");
    });

    await step("A3 real API with Snowflake disabled shows the not configured state", async () => {
      await state("disabled");
      assert((await page.locator("main").innerText()).includes("Games are unaffected"), "disabled copy missing");
      await shot("analytics-disabled");
    });

    await step("A4 recorded live data renders every section with observed and predicted labels", async () => {
      await intercept();
      await page.reload();
      await state("ready");
      const text = (await page.locator("main").innerText()).toUpperCase();
      const k = LIVE.dashboard.kpis;
      assert(text.includes(String(k.LOTS)) && text.includes(String(k.BIDS)), "KPI values missing");
      for (const h of ["Purse and spending", "Squad composition", "Lot competition", "CFAI decisions against outcomes", "CFAI profile comparison", "Insights"]) {
        assert(text.includes(h.toUpperCase()), `section ${h} missing`);
      }
      assert(text.includes("CFAI PREDICTION") && text.includes("OBSERVED"), "labels missing");
      assert(text.includes("NOT STATISTICALLY SIGNIFICANT"), "sample size note missing");
      const rows = await page.locator('[data-testid="franchise-table"] tbody tr').count();
      assert(rows === LIVE.dashboard.franchises.length, `expected ${LIVE.dashboard.franchises.length} franchise rows, saw ${rows}`);
      const top = LIVE.dashboard.lots[0];
      assert(text.includes(top.PLAYER_NAME.toUpperCase()), "top lot missing");
      await shot("analytics-ready-desktop");
    });

    await step("A5 filters change the decision and lot views", async () => {
      const before = await page.locator('[data-testid="alignment"] li').count();
      const profile = LIVE.dashboard.profiles.find((p) => p.BID_DECISIONS === 0)?.PROFILE_CODE ?? LIVE.dashboard.profiles[0].PROFILE_CODE;
      await page.getByLabel("CFAI profile").selectOption(profile);
      const after = await page.locator('[data-testid="alignment"] li').count();
      assert(after >= 1 && after <= before, `alignment rows ${before} -> ${after}`);
      await page.getByLabel("Sort by").selectOption("remaining");
      const first = await page.locator('[data-testid="franchise-table"] tbody tr').first().innerText();
      const most = [...LIVE.dashboard.franchises].sort((a, b) => b.REMAINING_PURSE_PAISE - a.REMAINING_PURSE_PAISE)[0];
      assert(first.startsWith(most.FRANCHISE_CODE), `expected ${most.FRANCHISE_CODE} first, saw ${first}`);
      await page.getByLabel("Contested lots only").check();
    });

    await step("A6 an insight shows the computed answer and a labelled AI summary", async () => {
      await page.getByRole("button", { name: "Which franchise spent the most?" }).click();
      const box = page.locator('[data-testid="insight"]');
      await box.waitFor();
      const text = (await box.innerText()).toUpperCase();
      assert(text.includes(LIVE.insights.top_spender.answer.toUpperCase()), "computed answer missing");
      assert(text.includes("AI SUMMARY"), "AI label missing");
      assert(text.includes("COMPUTED ANSWER IS THE REFERENCE"), "AI caveat missing");
      await shot("analytics-insight");
    });

    await step("A7 Cortex failure keeps the computed answer", async () => {
      const degraded = { ...LIVE.insights.top_spender, narrative: null, cortex: { state: "UNAVAILABLE", reason: "ANALYTICS_UNAVAILABLE" } };
      await intercept({ insight: json(degraded) });
      await page.getByRole("button", { name: "Which franchise spent the most?" }).click();
      await page.getByText("Cortex was unavailable").waitFor();
      assert(!(await page.locator('[data-testid="insight"]').innerText()).toUpperCase().includes("AI SUMMARY"), "AI label shown without a summary");
    });

    await step("A8 unavailable and not synced states", async () => {
      await intercept({ dashboard: apiError(504, "ANALYTICS_TIMEOUT", "The analytics query took too long") });
      await page.reload();
      await state("unavailable");
      assert(await page.getByRole("button", { name: "Try again" }).isVisible(), "retry missing");
      await intercept({ dashboard: apiError(404, "ANALYTICS_NOT_SYNCED", "not synced") });
      await page.reload();
      await state("not_synced");
    });

    await step("A9 mobile layout has no horizontal page overflow", async () => {
      await intercept();
      await page.setViewportSize({ width: 390, height: 844 });
      await page.reload();
      await state("ready");
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert(overflow <= 1, `page overflows by ${overflow}px`);
      await shot("analytics-ready-mobile");
    });
  } finally {
    await browser.close();
  }
}

main()
  .then(() => {
    console.log(`\n${results.length} analytics browser steps passed`);
  })
  .catch((err) => {
    console.error(err);
    for (const c of children) console.log(c.output.slice(-2000));
    process.exitCode = 1;
  })
  .finally(() => children.forEach(stop));
