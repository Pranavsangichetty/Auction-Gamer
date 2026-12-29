"use client";

import Link from "next/link";
import { useState } from "react";

import {
  Badge,
  EmptyState,
  ErrorState,
  FranchiseChip,
  Loading,
  OverseasBadge,
  PageHeader,
  Pagination,
  SelectFilter,
  StatTile,
} from "@/components/data";
import { Panel } from "@/components/ui";
import type { AuctionOverview, AuctionResult, Page } from "@/lib/api/catalog-types";
import { useApi } from "@/lib/api/useApi";
import { ROLE_LABEL, formatInr, formatInrShort } from "@/lib/format";

const dateFmt = new Intl.DateTimeFormat("en-IN", { dateStyle: "long", timeZone: "UTC" });

// Each season publishes its figures under its own metric names; every match that exists is shown.
const COMPARISONS: { label: string; computed: string; published: [string, string][] }[] = [
  { label: "Players registered", computed: "registered_players", published: [["auction_list", "shortlisted_players"], ["auction_list", "total_players"]] },
  { label: "Players sold", computed: "players_sold", published: [["auction_result", "players_sold"], ["auction_event", "players_sold"]] },
  { label: "Overseas sold", computed: "overseas_sold", published: [["auction_result", "overseas_sold_text"], ["auction_result", "overseas_sold_tile"], ["auction_event", "overseas_players_sold"]] },
  { label: "Uncapped sold", computed: "uncapped_sold", published: [["auction_result", "uncapped_sold_tile"]] },
];

function ResultsTable({ year }: { year: number }) {
  const [page, setPage] = useState(1);
  const [outcome, setOutcome] = useState("SOLD");
  const [franchise, setFranchise] = useState("");
  const query = new URLSearchParams({ page: String(page), page_size: "20" });
  if (outcome) query.set("outcome", outcome);
  if (franchise) query.set("franchise", franchise);
  const { data, error, loading, reload } = useApi<Page<AuctionResult>>(`/seasons/${year}/auction/results?${query}`);

  return (
    <Panel>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h2 className="font-display text-2xl uppercase tracking-wider">Auction results</h2>
        <div className="grid grid-cols-2 gap-3">
          <SelectFilter label="Outcome" value={outcome} onChange={(v) => { setOutcome(v); setPage(1); }} options={[["", "All entrants"], ["SOLD", "Sold"], ["UNSOLD", "Unsold"]]} />
          <SelectFilter label="Buyer" value={franchise} onChange={(v) => { setFranchise(v); setPage(1); }} options={[["", "Any"], ...["CSK", "DC", "GT", "KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH"].map((c) => [c, c] as [string, string])]} />
        </div>
      </div>
      <div className="mt-5">
        {loading && !data && <Loading label="Loading results" />}
        {error && <ErrorState error={error} onRetry={reload} />}
        {data && data.items.length === 0 && <EmptyState title="No results" />}
        {data && data.items.length > 0 && (
          <div aria-busy={loading} className={loading ? "opacity-60" : undefined}>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[680px] text-left text-sm">
                <thead className="text-[11px] uppercase tracking-[0.2em] text-white/45">
                  <tr>
                    <th className="py-2 pr-3 font-semibold">List no.</th>
                    <th className="py-2 pr-3 font-semibold">Player</th>
                    <th className="py-2 pr-3 font-semibold">Role</th>
                    <th className="py-2 pr-3 font-semibold">Buyer</th>
                    <th className="py-2 pr-3 text-right font-semibold">Reserve</th>
                    <th className="py-2 text-right font-semibold">Final</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {data.items.map((r) => (
                    <tr key={r.player.id}>
                      <td className="py-2 pr-3 text-white/50">{r.list_sr_no}</td>
                      <td className="py-2 pr-3">
                        <Link href={`/players/${r.player.id}`} className="font-medium text-white hover:text-gold-300">{r.player.full_name}</Link>{" "}
                        <OverseasBadge overseas={r.player.is_overseas} />
                      </td>
                      <td className="py-2 pr-3 text-white/70">{r.player.primary_role ? ROLE_LABEL[r.player.primary_role] : "—"}</td>
                      <td className="py-2 pr-3">{r.outcome === "SOLD" ? <FranchiseChip code={r.buyer_franchise_code} /> : <Badge tone="ember">Unsold</Badge>}</td>
                      <td className="py-2 pr-3 text-right text-white/60">{formatInrShort(r.reserve_price_paise)}</td>
                      <td className="py-2 text-right font-display text-base text-gold-300">{formatInrShort(r.final_price_paise)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )}
      </div>
    </Panel>
  );
}

export function AuctionOverviewView({ year }: { year: number }) {
  const { data: o, error, loading, reload } = useApi<AuctionOverview>(`/seasons/${year}/auction/overview`);
  if (loading) return <Loading label="Loading auction data" />;
  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!o) return null;

  const published = new Map(o.published.map((f) => [`${f.scope}:${f.metric}`, f]));
  const publishedSpend = published.get("auction_result:total_spend") ?? published.get("auction_event:total_spend");
  const openConflicts = o.conflicts.filter((c) => c.status === "open").length;

  return (
    <div className="space-y-8">
      <PageHeader eyebrow={`IPL ${o.season_year} · ${o.auction_type === "MINI" ? "Mini-auction" : "Mega auction"}`} title={<>Auction <span className="gold-text">{o.season_year}</span> in numbers</>}>
        Held on {dateFmt.format(new Date(o.held_on))} at {o.venue ?? "a venue not recorded"}. Figures are computed from
        player-level official records and shown next to the totals the IPL published.
      </PageHeader>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <StatTile label="Total spend" value={formatInr(o.computed.total_spend_paise)} hint={`Published: ${formatInr(publishedSpend?.value)}`} />
        <StatTile label="Players sold" value={o.computed.players_sold} hint={`${o.computed.players_unsold} unsold`} />
        <StatTile label="Overseas sold" value={o.computed.overseas_sold} />
        <StatTile label="Auction list" value={o.computed.registered_players} hint={`${o.computed.registered_indian} Indian, ${o.computed.registered_overseas} overseas`} />
      </div>

      <Panel>
        <h2 className="font-display text-2xl uppercase tracking-wider">Computed versus published</h2>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[520px] text-left text-sm">
            <thead className="text-[11px] uppercase tracking-[0.2em] text-white/45">
              <tr>
                <th className="py-2 pr-3 font-semibold">Measure</th>
                <th className="py-2 pr-3 font-semibold">From records</th>
                <th className="py-2 font-semibold">Published</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {COMPARISONS.map((row) => {
                const computed = o.computed[row.computed];
                return (
                  <tr key={row.label}>
                    <td className="py-2 pr-3 text-white/80">{row.label}</td>
                    <td className="py-2 pr-3 font-display text-lg text-white">{computed}</td>
                    <td className="py-2">
                      <span className="flex flex-wrap gap-2">
                        {row.published.map(([scope, metric]) => {
                          const f = published.get(`${scope}:${metric}`);
                          if (!f) return null;
                          return (
                            <Badge key={metric} tone={f.value === computed ? "pitch" : "ember"} title={f.source_text ?? undefined}>
                              {f.value} {f.value === computed ? "matches" : "differs"}
                            </Badge>
                          );
                        })}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel>
        <h2 className="font-display text-2xl uppercase tracking-wider">Franchise purses</h2>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-sm">
            <thead className="text-[11px] uppercase tracking-[0.2em] text-white/45">
              <tr>
                <th className="py-2 pr-3 font-semibold">Franchise</th>
                <th className="py-2 pr-3 text-right font-semibold">Auction purse</th>
                <th className="py-2 pr-3 text-right font-semibold">Spent</th>
                <th className="py-2 pr-3 text-right font-semibold">Bought</th>
                <th className="py-2 pr-3 text-right font-semibold">Purse left</th>
                <th className="py-2 text-right font-semibold">Squad</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {o.franchises.map((f) => (
                <tr key={f.franchise.code}>
                  <td className="py-2 pr-3"><FranchiseChip code={f.franchise.code} /> <span className="ml-2 text-white/70">{f.franchise.name}</span></td>
                  <td className="py-2 pr-3 text-right text-white/80">{formatInrShort(f.remaining_purse_paise)}</td>
                  <td className="py-2 pr-3 text-right text-gold-300">{formatInrShort(f.auction_spend_paise)}</td>
                  <td className="py-2 pr-3 text-right text-white/80">{f.players_bought}</td>
                  <td className="py-2 pr-3 text-right text-white/80">{formatInrShort(f.post_auction_purse_paise)}</td>
                  <td className="py-2 text-right text-white/80">{f.post_auction_squad_size ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <ResultsTable year={o.season_year} />

      <Panel>
        <h2 className="font-display text-2xl uppercase tracking-wider">
          Source disagreements <span className="text-white/40">({o.conflicts.length}, {openConflicts} open)</span>
        </h2>
        <p className="mt-2 text-sm text-white/55">
          Where official sources disagree, both values are kept and the reason for the value used is recorded.
          Player-level differences are listed on each player profile.
        </p>
        <ul className="mt-4 space-y-3 text-sm">
          {o.conflicts.map((c) => (
            <li key={`${c.entity_key}-${c.field}`} className="rounded-xl border border-white/10 bg-arena-950/50 p-3">
              <p className="flex flex-wrap items-center gap-2 font-semibold text-white">
                {c.entity_key} · {c.field.replace(/_/g, " ")}
                <Badge tone={c.status === "open" ? "ember" : "pitch"}>{c.status}</Badge>
              </p>
              <p className="mt-1 text-white/60">{c.observed.join(" · ")}</p>
              <p className="mt-1 text-white/50">{c.resolution_note}</p>
            </li>
          ))}
        </ul>
      </Panel>

      <Panel>
        <h2 className="font-display text-2xl uppercase tracking-wider">Sources</h2>
        <ul className="mt-4 space-y-2 text-sm">
          {o.sources.map((s) => (
            <li key={s.code}>
              <a href={s.url} target="_blank" rel="noopener noreferrer" className="text-gold-300 underline underline-offset-2">{s.title}</a>
              <span className="text-white/45"> · {s.publisher}{s.published_on ? ` · published ${s.published_on}` : ""} · retrieved {s.retrieved_at.slice(0, 10)}</span>
            </li>
          ))}
        </ul>
        <p className="mt-4 text-xs text-white/40">Source documents are linked, not copied. Logos and player images are not reproduced.</p>
      </Panel>
    </div>
  );
}
