"use client";

import Link from "next/link";

import { EmptyState, ErrorState, Loading, PageHeader, StatTile, VerificationBadge } from "@/components/data";
import { Panel } from "@/components/ui";
import type { FranchiseSeason } from "@/lib/api/catalog-types";
import { useApi } from "@/lib/api/useApi";
import { formatInr } from "@/lib/format";

export function FranchiseDirectory() {
  const { data, error, loading, reload } = useApi<FranchiseSeason[]>("/seasons/2026/franchises");

  return (
    <div>
      <PageHeader eyebrow="IPL 2026 season" title={<>The <span className="gold-text">ten</span> franchises</>}>
        Official franchise identities with their verified pre-auction position from the IPL 2026 retention
        announcement and their published post-auction purse.
      </PageHeader>
      {loading && <Loading label="Loading franchises" />}
      {error && <ErrorState error={error} onRetry={reload} />}
      {data && data.length === 0 && <EmptyState title="No franchises imported">Run the data import first.</EmptyState>}
      {data && data.length > 0 && (
        <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {data.map((fs) => (
            <li key={fs.franchise.code}>
              <Link href={`/franchises/${fs.franchise.code}`} className="group block h-full focus-visible:outline-none">
                <Panel className="h-full transition group-hover:border-gold-400/40 group-focus-visible:border-gold-400">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="font-display text-4xl tracking-wider text-gold-300">{fs.franchise.code}</p>
                      <h2 className="mt-1 text-lg font-semibold text-white">{fs.franchise.name}</h2>
                      <p className="text-sm text-white/50">{fs.franchise.city ?? "Home city not verified"}</p>
                    </div>
                    <VerificationBadge status={fs.verification_status} />
                  </div>
                  <div className="mt-6 grid grid-cols-2 gap-3">
                    <StatTile label="Auction purse" value={formatInr(fs.remaining_purse_paise)} />
                    <StatTile label="Retained" value={fs.retained_player_count} hint={`${fs.retained_overseas_count} overseas`} />
                    <StatTile label="Slots open" value={fs.available_slots ?? "—"} hint={`${fs.available_overseas_slots ?? "—"} overseas`} />
                    <StatTile label="Bought" value={fs.players_bought} hint={formatInr(fs.auction_spend_paise)} />
                  </div>
                </Panel>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
