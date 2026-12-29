"use client";

import Link from "next/link";

import { Badge, EmptyState, ErrorState, Loading, PageHeader } from "@/components/data";
import { Panel } from "@/components/ui";
import type { SeasonAvailability, SeasonEntry } from "@/lib/api/catalog-types";
import { useApi } from "@/lib/api/useApi";

const AVAILABILITY: Record<SeasonAvailability, { label: string; tone: "pitch" | "gold" | "ember" | "muted" }> = {
  HISTORICALLY_VERIFIED: { label: "Historically verified", tone: "pitch" },
  SIMULATION_ONLY: { label: "Simulation only", tone: "gold" },
  PARTIALLY_CONFIGURED: { label: "Partially verified", tone: "ember" },
  NOT_YET_CONFIGURED: { label: "Not yet configured", tone: "muted" },
};

const FORMAT = { MEGA: "Mega auction", MINI: "Mini-auction", UNKNOWN: "Format not set" } as const;

function formatNote(s: SeasonEntry): string {
  if (s.format_verification === "VERIFIED_OFFICIAL") return "Format stated by an official source";
  if (s.format_verification === "INFERRED") return "Format inferred and not stated by a source";
  return "Format unverified";
}

export function SeasonRegistry() {
  const { data, error, loading, reload } = useApi<SeasonEntry[]>("/seasons");

  return (
    <div>
      <PageHeader eyebrow="Season registry" title={<>Choose your <span className="gold-text">season</span></>}>
        Every IPL season from 2022 to 2027 has its own rules and data. A season only becomes playable as a
        historical auction once its rules and data are verified. Simulation results are always labelled as simulated.
      </PageHeader>
      {loading && <Loading label="Loading seasons" />}
      {error && <ErrorState error={error} onRetry={reload} />}
      {data && data.length === 0 && <EmptyState title="No seasons registered">Apply the database migrations first.</EmptyState>}
      {data && data.length > 0 && (
        <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {data.map((s) => {
            const a = AVAILABILITY[s.availability];
            return (
              <li key={s.year}>
                <Panel className="flex h-full flex-col">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="font-display text-4xl tracking-wider text-gold-300">{s.year}</p>
                      <h2 className="mt-1 text-lg font-semibold text-white">{FORMAT[s.auction_format]}</h2>
                      <p className="text-sm text-white/50">{formatNote(s)}</p>
                    </div>
                    <Badge tone={a.tone} title={`Data status: ${s.data_status}`}>
                      {a.label}
                    </Badge>
                  </div>
                  <dl className="mt-5 grid grid-cols-2 gap-3 text-sm">
                    <div>
                      <dt className="text-white/50">Historical mode</dt>
                      <dd className="font-semibold">{s.historical_eligible ? "Available" : "Locked"}</dd>
                    </div>
                    <div>
                      <dt className="text-white/50">Simulation mode</dt>
                      <dd className="font-semibold">{s.simulation_eligible ? "Available" : "Needs data"}</dd>
                    </div>
                    <div>
                      <dt className="text-white/50">Franchise records</dt>
                      <dd className="font-semibold">{s.franchise_count}</dd>
                    </div>
                    <div>
                      <dt className="text-white/50">Auction record</dt>
                      <dd className="font-semibold">{s.has_auction ? "Imported" : "Not imported"}</dd>
                    </div>
                  </dl>
                  {s.notes && <p className="mt-4 text-xs text-white/55">{s.notes}</p>}
                  {s.has_auction && (
                    <Link href={`/auction/${s.year}`} className="mt-auto pt-4 text-sm text-gold-300 underline underline-offset-2">
                      View the {s.year} auction record
                    </Link>
                  )}
                </Panel>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
