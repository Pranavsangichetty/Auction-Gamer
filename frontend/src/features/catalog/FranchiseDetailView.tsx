"use client";

import Link from "next/link";

import {
  Badge,
  EmptyState,
  ErrorState,
  Loading,
  OverseasBadge,
  PageHeader,
  SourceNote,
  StatTile,
  VerificationBadge,
} from "@/components/data";
import { Panel } from "@/components/ui";
import type { FranchiseDetail, RosterEntry } from "@/lib/api/catalog-types";
import { useApi } from "@/lib/api/useApi";
import { ACQUISITION_LABEL, ROLE_LABEL, formatInr, formatInrShort } from "@/lib/format";

function RosterTable({ title, entries }: { title: string; entries: RosterEntry[] }) {
  if (entries.length === 0) return null;
  return (
    <div className="overflow-x-auto">
      <h3 className="mb-2 font-display text-xl uppercase tracking-wider text-white/80">
        {title} <span className="text-white/40">({entries.length})</span>
      </h3>
      <table className="w-full min-w-[560px] text-left text-sm">
        <thead className="text-[11px] uppercase tracking-[0.2em] text-white/45">
          <tr>
            <th className="py-2 pr-3 font-semibold">Player</th>
            <th className="py-2 pr-3 font-semibold">Role</th>
            <th className="py-2 pr-3 font-semibold">Status</th>
            <th className="py-2 text-right font-semibold">Amount</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-white/5">
          {entries.map((e) => (
            <tr key={e.player.id}>
              <td className="py-2 pr-3">
                <Link href={`/players/${e.player.id}`} className="font-medium text-white hover:text-gold-300">
                  {e.player.full_name}
                </Link>
              </td>
              <td className="py-2 pr-3 text-white/70">{e.player.primary_role ? ROLE_LABEL[e.player.primary_role] : <span className="text-white/35">Not published</span>}</td>
              <td className="py-2 pr-3">
                <span className="flex flex-wrap gap-1.5">
                  <OverseasBadge overseas={e.is_overseas} />
                  {e.acquisition_type === "TRADE" && <Badge tone="gold">Traded in</Badge>}
                </span>
              </td>
              <td className="py-2 text-right font-display text-base tracking-wide text-gold-300">{formatInrShort(e.contract_amount_paise)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function FranchiseDetailView({ code }: { code: string }) {
  const { data, error, loading, reload } = useApi<FranchiseDetail>(`/franchises/${encodeURIComponent(code)}`);

  if (loading) return <Loading label="Loading franchise" />;
  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!data) return null;

  const season = data.seasons[0];
  const retained = data.roster.filter((e) => e.acquisition_type !== "AUCTION");
  const bought = data.roster.filter((e) => e.acquisition_type === "AUCTION");

  return (
    <div className="space-y-8">
      <PageHeader eyebrow={`${data.franchise.code} · IPL ${data.season_year ?? ""}`} title={<span className="gold-text">{data.franchise.name}</span>}>
        <span className="flex flex-wrap items-center gap-2">
          <VerificationBadge status={data.franchise.verification_status} />
          <span>{data.franchise.city ?? "Home city not verified"}</span>
          {data.franchise.ipl_profile_url && (
            <a href={data.franchise.ipl_profile_url} target="_blank" rel="noopener noreferrer" className="text-gold-300 underline underline-offset-2">
              Official IPL profile
            </a>
          )}
        </span>
      </PageHeader>

      {season ? (
        <Panel>
          <h2 className="font-display text-2xl uppercase tracking-wider">Purse and squad</h2>
          <div className="mt-5 grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
            <StatTile label="Total purse" value={formatInr(season.total_purse_paise)} />
            <StatTile label="Retained spend" value={formatInr(season.retained_spend_paise)} hint={`${season.retained_player_count} players`} />
            <StatTile label="Auction purse" value={formatInr(season.remaining_purse_paise)} hint={`${season.available_slots} slots, ${season.available_overseas_slots} overseas`} />
            <StatTile label="Auction spend" value={formatInr(season.auction_spend_paise)} hint={`${season.players_bought} bought`} />
            <StatTile label="Purse left" value={formatInr(season.post_auction_purse_paise)} hint="Published after the auction" />
            <StatTile label="Final squad" value={season.post_auction_squad_size ?? "—"} hint={`${season.post_auction_overseas_count ?? "—"} overseas (published)`} />
          </div>
          {season.notes && <p className="mt-4 text-sm text-orange-200/80">{season.notes}</p>}
          <div className="mt-4">
            <SourceNote title={season.source.title} url={season.source.url} date={season.source.published_on} />
          </div>
        </Panel>
      ) : (
        <EmptyState title="No season record" />
      )}

      <Panel className="space-y-8">
        <h2 className="font-display text-2xl uppercase tracking-wider">Squad</h2>
        {data.roster.length === 0 ? (
          <EmptyState title="No roster imported" />
        ) : (
          <>
            <RosterTable title={`${ACQUISITION_LABEL.RETAINED} and traded`} entries={retained} />
            <RosterTable title="Bought at the auction" entries={bought} />
          </>
        )}
      </Panel>

      <Panel>
        <h2 className="font-display text-2xl uppercase tracking-wider">Released before the auction</h2>
        {data.releases.length === 0 ? (
          <p className="mt-3 text-white/50">No released players recorded.</p>
        ) : (
          <ul className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {data.releases.map((r) => (
              <li key={r.player_id} className="flex items-center justify-between gap-2 rounded-xl border border-white/10 bg-arena-950/50 px-3 py-2">
                <Link href={`/players/${r.player_id}`} className="text-sm text-white hover:text-gold-300">
                  {r.full_name}
                </Link>
                <span className="flex items-center gap-2">
                  {r.is_overseas && <Badge tone="sky">OS</Badge>}
                  <span className="text-xs text-white/50">{formatInrShort(r.previous_contract_paise)}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
