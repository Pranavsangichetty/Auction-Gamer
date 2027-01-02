"use client";

import Link from "next/link";
import { useState } from "react";

import { Badge, EmptyState, Loading, SelectFilter, StatTile } from "@/components/data";
import { Alert, Button, Panel } from "@/components/ui";
import { clsx } from "@/components/ui/clsx";
import { ApiError, apiFetch } from "@/lib/api/client";
import { useApi } from "@/lib/api/useApi";
import {
  ALIGNMENT_LABEL,
  alignmentTotals,
  analyticsView,
  barWidth,
  money,
  pct,
  profileLabel,
  roleMatrix,
  sortFranchises,
} from "@/lib/analytics";
import type { AnalyticsAuction, AnalyticsStatus, Dashboard, FranchiseSort, Insight } from "@/lib/analytics";
import { ROLE_LABEL } from "@/lib/format";

const roleName = (r: string) => (r === "UNKNOWN" ? "Role not recorded" : (ROLE_LABEL[r] ?? r));
const ratio = (v: number | null) => (v === null ? "n/a" : `${v.toFixed(2)}x`);

/** Observed facts use gold; CFAI predictions use sky blue everywhere on this page. */
function Kind({ predicted }: { predicted?: boolean }) {
  return predicted ? <Badge tone="sky">CFAI prediction</Badge> : <Badge tone="gold">Observed</Badge>;
}

function Section({ title, predicted, mixed, children, hint }: { title: string; predicted?: boolean; mixed?: boolean; hint?: string; children: React.ReactNode }) {
  return (
    <Panel className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-2xl uppercase tracking-wide">{title}</h2>
        <div className="flex gap-2">
          {mixed ? (
            <>
              <Kind />
              <Kind predicted />
            </>
          ) : (
            <Kind predicted={predicted} />
          )}
        </div>
      </div>
      {hint && <p className="text-sm text-white/55">{hint}</p>}
      {children}
    </Panel>
  );
}

function Bar({ value, max, tone = "gold", label }: { value: number | null; max: number; tone?: "gold" | "sky" | "pitch"; label: string }) {
  const color = { gold: "bg-gold-400", sky: "bg-sky-400", pitch: "bg-pitch-400" }[tone];
  return (
    <div className="h-2.5 w-full overflow-hidden rounded-full bg-white/10" role="img" aria-label={label}>
      <div className={clsx("h-full rounded-full", color)} style={{ width: `${barWidth(value, max)}%` }} />
    </div>
  );
}

function Notice({ kind, message, onRetry }: { kind: string; message?: string; onRetry?: () => void }) {
  const copy: Record<string, [string, string]> = {
    disabled: ["Analytics is not configured", "Snowflake analytics is switched off for this server. Games are unaffected."],
    unavailable: ["Analytics is temporarily unavailable", message ?? "Snowflake did not answer in time. Try again shortly."],
    not_synced: ["Not in analytics yet", "This auction has finished but has not been synced to Snowflake. It appears after the next analytics sync."],
    not_found: ["Auction not found", "This auction does not exist or you are not a member of it."],
    signed_out: ["Session expired", "Sign in again to view analytics."],
    empty: ["No analytics data", "The analytics service returned no figures for this auction."],
    none: ["No finished auctions in analytics", "Complete an auction and run the analytics sync to see it here."],
    error: ["Could not load analytics", message ?? ""],
  };
  const [title, body] = copy[kind] ?? copy.error;
  return (
    <div role={kind === "error" || kind === "unavailable" ? "alert" : "status"} data-analytics-state={kind} className="space-y-4">
      <EmptyState title={title}>{body}</EmptyState>
      <div className="flex justify-center gap-4">
        {onRetry && (kind === "error" || kind === "unavailable") && (
          <Button variant="ghost" className="px-4 py-2 text-sm" onClick={onRetry}>
            Try again
          </Button>
        )}
        <Link href="/play" className="text-sm text-gold-300 underline underline-offset-2">
          Back to play
        </Link>
      </div>
    </div>
  );
}

export function AnalyticsDashboard() {
  const status = useApi<AnalyticsStatus>("/analytics/status");
  const list = useApi<AnalyticsAuction[]>(status.data?.state === "CONFIGURED" ? "/analytics/auctions" : null);
  const [picked, setPicked] = useState<string | null>(null);
  const auctionId = picked ?? list.data?.[0]?.auction_id ?? null;
  const dash = useApi<Dashboard>(auctionId ? `/analytics/auctions/${encodeURIComponent(auctionId)}` : null);

  if (status.loading) return <Loading label="Checking analytics" />;
  if (status.error) return <Notice kind={analyticsView(false, status.error, null).kind} message={status.error.message} onRetry={status.reload} />;
  if (status.data?.state !== "CONFIGURED") return <Notice kind="disabled" />;
  if (list.loading) return <Loading label="Loading analysed auctions" />;
  if (list.error) return <Notice kind={analyticsView(false, list.error, null).kind} message={list.error.message} onRetry={list.reload} />;
  if (!list.data?.length) return <Notice kind="none" />;

  const view = analyticsView(dash.loading || !auctionId, dash.error, dash.data);
  return (
    <div className="space-y-6" data-analytics-state={view.kind}>
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.3em] text-gold-300">CFAI · Cricket Franchise Auction Intelligence</p>
          <h1 className="mt-2 font-display text-4xl uppercase tracking-tight sm:text-5xl">
            Auction <span className="gold-text">analytics</span>
          </h1>
        </div>
        <div className="w-full sm:w-80">
          <SelectFilter
            label="Auction"
            value={auctionId ?? ""}
            onChange={setPicked}
            options={list.data.map((a) => [a.auction_id, `${a.name ?? "Auction"} · ${a.mode} · ${a.ended_at ? new Date(a.ended_at).toLocaleDateString("en-IN") : ""}`])}
          />
        </div>
      </header>
      {view.kind === "loading" && <Loading label="Loading analytics" />}
      {view.kind === "ready" && <Body data={view.data} questions={status.data.questions} cortex={status.data.cortex === "CONFIGURED"} />}
      {view.kind !== "loading" && view.kind !== "ready" && (
        <Notice kind={view.kind} message={"message" in view ? view.message : undefined} onRetry={dash.reload} />
      )}
    </div>
  );
}

function Body({ data, questions, cortex }: { data: Dashboard; questions: AnalyticsStatus["questions"]; cortex: boolean }) {
  const k = data.kpis!;
  const [sort, setSort] = useState<FranchiseSort>("spent");
  const [profile, setProfile] = useState<string>("");
  const [contestedOnly, setContestedOnly] = useState(false);
  const franchises = sortFranchises(data.franchises, sort);
  const maxPurse = Math.max(0, ...data.franchises.map((f) => f.STARTING_PURSE_PAISE ?? 0));
  const roles = roleMatrix(data.squads);
  const maxRole = Math.max(0, ...roles.rows.flatMap((r) => Object.values(r.counts)));
  const lots = data.lots.filter((l) => !contestedOnly || l.IS_CONTESTED);
  const maxBids = Math.max(0, ...data.lots.map((l) => l.BID_COUNT));
  const alignment = alignmentTotals(data.alignment, profile || null);
  const alignTotal = alignment.reduce((a, b) => a + b.decisions, 0);
  const valuations = data.valuations.filter((v) => !profile || v.PROFILE_CODE === profile);
  const maxError = Math.max(0, ...data.profiles.map((p) => p.MEAN_ABS_VALUATION_ERROR_PAISE ?? 0));

  return (
    <>
      <Alert tone="info">
        {data.sample.note} Gold figures are observed facts from accepted results. Sky blue figures are CFAI predictions recorded when each decision was made.
      </Alert>

      <section aria-label="Auction overview" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <StatTile label="Lots" value={k.LOTS} hint={`${k.SOLD_LOTS} sold · ${k.UNSOLD_LOTS} unsold · ${k.WITHDRAWN_LOTS} withdrawn`} />
        <StatTile label="Total spend" value={money(k.TOTAL_SPEND_PAISE)} hint={k.TOP_SOLD_PRICE_PAISE ? `Top sale ${money(k.TOP_SOLD_PRICE_PAISE)}` : "No sales"} />
        <StatTile label="Bids" value={k.BIDS} hint={`${k.HUMAN_BIDS} human · ${k.AI_BIDS} AI`} />
        <StatTile label="Human bid share" value={k.HUMAN_BID_SHARE === null ? "n/a" : `${Math.round(k.HUMAN_BID_SHARE * 100)}%`} />
        <StatTile label="Contested lots" value={k.CONTESTED_LOTS} hint="Two or more bidding teams" />
        <StatTile label="CFAI decisions" value={k.CFAI_DECISIONS} hint={`${k.PARTICIPANTS} seats · ${k.HUMAN_PARTICIPANTS} human`} />
      </section>

      <Section title="Purse and spending" hint="Bars show spent (gold) within each team's starting auction purse. Efficiency compares what a team paid with the reserve prices of the players it bought.">
        <div className="w-44">
          <SelectFilter label="Sort by" value={sort} onChange={(v) => setSort(v as FranchiseSort)} options={[["spent", "Spent"], ["remaining", "Remaining purse"], ["squad", "Squad size"], ["code", "Team code"]]} />
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-sm" data-testid="franchise-table">
            <thead className="text-[11px] uppercase tracking-[0.2em] text-white/45">
              <tr>
                <th className="py-2">Team</th>
                <th className="w-1/4">Purse used</th>
                <th className="text-right">Spent</th>
                <th className="text-right">Remaining</th>
                <th className="text-right">Buys</th>
                <th className="text-right">Avg per buy</th>
                <th className="text-right">Paid vs reserve</th>
                <th className="text-right">Squad</th>
              </tr>
            </thead>
            <tbody>
              {franchises.map((f) => (
                <tr key={f.FRANCHISE_CODE} className="border-t border-white/5">
                  <td className="py-2 font-semibold">
                    {f.FRANCHISE_CODE} <span className="text-xs font-normal text-white/45">{f.CONTROLLER_TYPE === "HUMAN" ? "Human" : "AI"}</span>
                  </td>
                  <td className="pr-4">
                    <Bar value={f.SPENT_PAISE} max={f.STARTING_PURSE_PAISE ?? maxPurse} label={`${f.FRANCHISE_CODE} used ${pct(f.SPENT_PAISE, f.STARTING_PURSE_PAISE) ?? 0}% of purse`} />
                  </td>
                  <td className="text-right">{money(f.SPENT_PAISE)}</td>
                  <td className="text-right">{money(f.REMAINING_PURSE_PAISE)}</td>
                  <td className="text-right">{f.AUCTION_BUYS}</td>
                  <td className="text-right">{f.AVG_PRICE_PER_BUY_PAISE === null ? "n/a" : money(f.AVG_PRICE_PER_BUY_PAISE)}</td>
                  <td className="text-right">{ratio(f.SPEND_TO_RESERVE_RATIO)}</td>
                  <td className="text-right">
                    {f.SQUAD_COUNT ?? "n/a"} <span className="text-xs text-white/45">({f.OVERSEAS_COUNT ?? 0} overseas)</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <Section title="Squad composition" hint="Final squads by primary role, including carried-over players.">
        {roles.rows.length === 0 ? (
          <EmptyState title="No squads recorded" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] text-left text-sm">
              <thead className="text-[11px] uppercase tracking-[0.2em] text-white/45">
                <tr>
                  <th className="py-2">Team</th>
                  {roles.roles.map((r) => (
                    <th key={r}>{roleName(r)}</th>
                  ))}
                  <th className="text-right">Total</th>
                </tr>
              </thead>
              <tbody>
                {roles.rows.map((row) => (
                  <tr key={row.code} className="border-t border-white/5">
                    <td className="py-2 font-semibold">{row.code}</td>
                    {roles.roles.map((r) => (
                      <td key={r} className="pr-3">
                        <div className="flex items-center gap-2">
                          <span className="w-5 text-right tabular-nums">{row.counts[r] ?? 0}</span>
                          <Bar value={row.counts[r] ?? 0} max={maxRole} tone="pitch" label={`${row.code} ${roleName(r)} ${row.counts[r] ?? 0}`} />
                        </div>
                      </td>
                    ))}
                    <td className="text-right font-semibold">{row.total}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section title="Lot competition" hint="Lots that drew a bid or were sold, strongest bidding first (top 50).">
        <label className="flex items-center gap-2 text-sm text-white/70">
          <input type="checkbox" checked={contestedOnly} onChange={(e) => setContestedOnly(e.target.checked)} className="accent-gold-400" />
          Contested lots only
        </label>
        {lots.length === 0 ? (
          <EmptyState title="No bidding recorded" />
        ) : (
          <ul className="space-y-3">
            {lots.map((l) => (
              <li key={l.LOT_NUMBER} className="rounded-xl border border-white/10 bg-arena-950/50 p-3">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <p className="font-semibold">
                    #{l.LOT_NUMBER} {l.PLAYER_NAME ?? "Unknown player"} <span className="text-xs text-white/45">{l.PRIMARY_ROLE ? roleName(l.PRIMARY_ROLE) : ""}</span>
                  </p>
                  <p className="text-sm text-white/70">
                    {l.OUTCOME === "SOLD" ? `Sold to ${l.BUYER_FRANCHISE_CODE} for ${money(l.FINAL_PRICE_PAISE)} (${ratio(l.PRICE_TO_RESERVE_RATIO)} reserve)` : (l.OUTCOME ?? "No result")}
                  </p>
                </div>
                <div className="mt-2 flex items-center gap-3 text-xs text-white/55">
                  <span className="w-44 shrink-0">
                    {l.BID_COUNT} bids · {l.BIDDING_FRANCHISES} teams · {l.HUMAN_BIDS} human
                  </span>
                  <Bar value={l.BID_COUNT} max={maxBids} label={`${l.BID_COUNT} bids`} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="CFAI decisions against outcomes" mixed hint="Each CFAI decision (the prediction) compared with what actually happened to the lot (the observation).">
        <div className="w-64">
          <SelectFilter label="CFAI profile" value={profile} onChange={setProfile} options={[["", "All profiles"], ...data.profiles.map((p) => [p.PROFILE_CODE, profileLabel(p.PROFILE_CODE)] as [string, string])]} />
        </div>
        {alignment.length === 0 ? (
          <EmptyState title="No CFAI decisions recorded" />
        ) : (
          <ul className="space-y-2" data-testid="alignment">
            {alignment.map((a) => (
              <li key={a.key} className="grid grid-cols-[minmax(0,12rem)_1fr_4rem] items-center gap-3 text-sm">
                <span>{ALIGNMENT_LABEL[a.key] ?? a.key}</span>
                <Bar value={a.decisions} max={alignTotal} tone="sky" label={`${a.decisions} decisions`} />
                <span className="text-right tabular-nums">
                  {a.decisions} <span className="text-white/45">({pct(a.decisions, alignTotal)}%)</span>
                </span>
              </li>
            ))}
          </ul>
        )}
        {valuations.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-sm" data-testid="valuations">
              <caption className="pb-2 text-left text-xs text-white/50">Sold lots: latest CFAI valuation per team against the observed price.</caption>
              <thead className="text-[11px] uppercase tracking-[0.2em] text-white/45">
                <tr>
                  <th className="py-2">Player</th>
                  <th>Team · profile</th>
                  <th className="text-right text-sky-300">Predicted value</th>
                  <th className="text-right text-gold-300">Observed price</th>
                  <th className="text-right">Gap</th>
                  <th className="text-right">Within max bid</th>
                </tr>
              </thead>
              <tbody>
                {valuations.map((v, i) => (
                  <tr key={`${v.PLAYER_NAME}-${v.DECISION_FRANCHISE_CODE}-${i}`} className="border-t border-white/5">
                    <td className="py-2">{v.PLAYER_NAME}</td>
                    <td>
                      {v.DECISION_FRANCHISE_CODE} <span className="text-xs text-white/45">{profileLabel(v.PROFILE_CODE)}</span>
                    </td>
                    <td className="text-right text-sky-300">{money(v.PREDICTED_VALUATION_PAISE)}</td>
                    <td className="text-right text-gold-300">{money(v.OBSERVED_FINAL_PRICE_PAISE)}</td>
                    <td className="text-right">{money(v.PRICE_MINUS_PREDICTED_VALUATION_PAISE, true)}</td>
                    <td className="text-right">{v.PRICE_WITHIN_PREDICTED_MAX === null ? "n/a" : v.PRICE_WITHIN_PREDICTED_MAX ? "Yes" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section title="CFAI profile comparison" mixed hint="Valuation gap is the mean absolute difference between CFAI's predicted value and the observed price on sold lots. Lower is closer. One auction only.">
        {data.profiles.length === 0 ? (
          <EmptyState title="No CFAI profiles in this auction" />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" data-testid="profiles">
            {data.profiles.map((p) => (
              <div key={p.PROFILE_CODE} className="rounded-xl border border-white/10 bg-arena-950/50 p-4">
                <p className="font-display text-lg uppercase tracking-wide">{profileLabel(p.PROFILE_CODE)}</p>
                <p className="mt-1 text-xs text-white/50">
                  {p.DECISIONS} decisions · {p.BID_DECISIONS} bids · {p.PASS_DECISIONS} passes · {p.LOTS_WON} lots won
                </p>
                <div className="mt-3 space-y-1 text-sm">
                  <div className="flex justify-between">
                    <span className="text-sky-300">Valuation gap</span>
                    <span>{p.MEAN_ABS_VALUATION_ERROR_PAISE === null ? "n/a" : money(p.MEAN_ABS_VALUATION_ERROR_PAISE)}</span>
                  </div>
                  <Bar value={p.MEAN_ABS_VALUATION_ERROR_PAISE} max={maxError} tone="sky" label="valuation gap" />
                  <p className="text-xs text-white/45">{p.VALUATION_ERROR_SAMPLES} estimates on sold lots</p>
                </div>
              </div>
            ))}
          </div>
        )}
      </Section>

      <Insights auctionId={data.auction_id} questions={questions} cortex={cortex} />
    </>
  );
}

function Insights({ auctionId, questions, cortex }: { auctionId: string; questions: AnalyticsStatus["questions"]; cortex: boolean }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [result, setResult] = useState<Insight | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function ask(id: string) {
    setBusy(id);
    setError(null);
    try {
      setResult(
        await apiFetch<Insight>(`/analytics/auctions/${encodeURIComponent(auctionId)}/insights`, {
          method: "POST",
          headers: { "X-AG-CSRF": "1" },
          body: JSON.stringify({ question_id: id }),
        }),
      );
    } catch (e) {
      setResult(null);
      setError(e instanceof ApiError ? e.message : "Could not answer that question");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Panel className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-2xl uppercase tracking-wide">Insights</h2>
        <Badge tone={cortex ? "sky" : "muted"}>{cortex ? "Cortex summaries on" : "Computed answers only"}</Badge>
      </div>
      <p className="text-sm text-white/55">Pick a question. The answer is computed from the analytics views. When Cortex is on, an AI summary of the same facts is added and labelled.</p>
      <div className="flex flex-wrap gap-2">
        {questions.map((q) => (
          <Button key={q.id} variant="ghost" className="px-3 py-2 text-sm normal-case tracking-normal" pending={busy === q.id} disabled={busy !== null} onClick={() => ask(q.id)}>
            {q.text}
          </Button>
        ))}
      </div>
      {error && <Alert>{error}</Alert>}
      {result && (
        <div className="space-y-3 rounded-xl border border-white/10 bg-arena-950/50 p-4" data-testid="insight">
          <p className="text-xs uppercase tracking-[0.2em] text-white/45">{result.question}</p>
          <p className="text-lg">
            <Badge tone="gold">Computed</Badge> <span className="ml-2">{result.answer}</span>
          </p>
          {result.narrative && (
            <p className="text-sm text-white/75">
              <Badge tone="sky">AI summary · {result.cortex.model}</Badge> <span className="ml-2">{result.narrative}</span>
            </p>
          )}
          {result.cortex.state === "UNAVAILABLE" && <p className="text-xs text-white/50">Cortex was unavailable, so only the computed answer is shown.</p>}
          <p className="text-xs text-white/40">AI summaries can be wrong. The computed answer is the reference.</p>
        </div>
      )}
    </Panel>
  );
}
