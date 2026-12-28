"use client";

import Link from "next/link";

import { Badge, ErrorState, FranchiseChip, Loading, OverseasBadge, PageHeader, VerificationBadge } from "@/components/data";
import { Panel } from "@/components/ui";
import type { PlayerDetail, PlayerStats } from "@/lib/api/catalog-types";
import { useApi } from "@/lib/api/useApi";
import { ACQUISITION_LABEL, ROLE_LABEL, capitalise, formatInr } from "@/lib/format";

const FIELD_LABEL: Record<string, string> = {
  country: "Country",
  is_overseas: "Nationality status",
  date_of_birth: "Date of birth",
  batting_style: "Batting style",
  bowling_style: "Bowling style",
  primary_role: "Role",
  is_wicketkeeper: "Wicketkeeper",
};

function Fact({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <dt className="text-[11px] uppercase tracking-[0.2em] text-white/45">{label}</dt>
      <dd className="mt-1 text-white">{value ?? <span className="text-white/35">Not published</span>}</dd>
    </div>
  );
}

const dateFmt = new Intl.DateTimeFormat("en-IN", { dateStyle: "long", timeZone: "UTC" });

export function PlayerProfile({ id }: { id: string }) {
  const { data: p, error, loading, reload } = useApi<PlayerDetail>(`/players/${encodeURIComponent(id)}`);
  const stats = useApi<PlayerStats>(p ? `/players/${encodeURIComponent(id)}/statistics` : null);

  if (loading) return <Loading label="Loading player" />;
  if (error) return <ErrorState error={error} onRetry={reload} />;
  if (!p) return null;

  const batting = p.batting_style === "LHB" ? "Left-hand bat" : p.batting_style === "RHB" ? "Right-hand bat" : null;

  return (
    <div className="space-y-8">
      <PageHeader eyebrow="Player profile" title={<span className="gold-text">{p.full_name}</span>}>
        <span className="flex flex-wrap items-center gap-2">
          <VerificationBadge status={p.verification_status} />
          <OverseasBadge overseas={p.is_overseas} />
          {p.primary_role && <Badge tone="gold">{ROLE_LABEL[p.primary_role]}</Badge>}
          {p.ipl_profile_url && (
            <a href={p.ipl_profile_url} target="_blank" rel="noopener noreferrer" className="text-sm text-gold-300 underline underline-offset-2">
              Official IPL profile
            </a>
          )}
        </span>
      </PageHeader>

      <div className="grid gap-6 lg:grid-cols-[1.2fr_1fr]">
        <Panel>
          <h2 className="font-display text-2xl uppercase tracking-wider">Identity</h2>
          <dl className="mt-5 grid grid-cols-2 gap-5 text-sm">
            <Fact label="Country" value={p.country} />
            <Fact label="Date of birth" value={p.date_of_birth ? dateFmt.format(new Date(p.date_of_birth)) : null} />
            <Fact label="Batting" value={batting} />
            <Fact label="Bowling" value={p.bowling_style} />
            <Fact label="Wicketkeeper" value={p.is_wicketkeeper === null ? null : p.is_wicketkeeper ? "Yes" : "No"} />
            <Fact label="State association" value={p.state_association} />
          </dl>
          {p.missing_fields.length > 0 && (
            <p className="mt-5 rounded-xl border border-white/10 bg-arena-950/60 p-3 text-xs text-white/55">
              Not in any imported official record yet: {p.missing_fields.map((f) => FIELD_LABEL[f] ?? f).join(", ")}.
            </p>
          )}
          <p className="mt-3 text-xs text-white/40">Player images are not shown until usage rights are confirmed.</p>
        </Panel>

        <Panel>
          <h2 className="font-display text-2xl uppercase tracking-wider">Season statistics</h2>
          {stats.loading && <Loading label="Loading statistics" />}
          {stats.data && stats.data.items.length === 0 && <p className="mt-4 text-sm text-white/60">{stats.data.note}</p>}
          {stats.error && <p className="mt-4 text-sm text-orange-200">{stats.error.message}</p>}
        </Panel>
      </div>

      <Panel>
        <h2 className="font-display text-2xl uppercase tracking-wider">Franchise history</h2>
        {p.rosters.length === 0 && p.releases.length === 0 ? (
          <p className="mt-3 text-white/50">No squad records imported.</p>
        ) : (
          <ul className="mt-4 space-y-2 text-sm">
            {p.rosters.map((r) => (
              <li key={`${r.season_year}-${r.franchise_code}-${r.acquisition_type}`} className="flex flex-wrap items-center gap-3">
                <span className="font-display text-lg text-white/60">{r.season_year}</span>
                <FranchiseChip code={r.franchise_code} />
                <span className="text-white/80">{ACQUISITION_LABEL[r.acquisition_type] ?? r.acquisition_type}</span>
                <span className="text-gold-300">{formatInr(r.contract_amount_paise)}</span>
              </li>
            ))}
            {p.releases.map((r) => (
              <li key={`rel-${r.season_year}-${r.franchise_code}`} className="flex flex-wrap items-center gap-3">
                <span className="font-display text-lg text-white/60">{r.season_year}</span>
                <FranchiseChip code={r.franchise_code} />
                <span className="text-white/80">Released</span>
                <span className="text-white/50">previous contract {formatInr(r.previous_contract_paise)}</span>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel>
        <h2 className="font-display text-2xl uppercase tracking-wider">Auction history</h2>
        {p.auction_records.length === 0 ? (
          <p className="mt-3 text-white/50">Not on an imported auction list.</p>
        ) : (
          <div className="mt-4 space-y-3">
            {p.auction_records.map((a) => (
              <div key={a.event_code} className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-2xl border border-white/10 bg-arena-950/50 p-4 text-sm">
                <span className="font-display text-xl text-white">IPL {a.season_year} {capitalise(a.auction_type)}-auction</span>
                <span className="text-white/60">List no. {a.list_sr_no} · Set {a.set_code}</span>
                {a.capped_status && <Badge>{capitalise(a.capped_status)}</Badge>}
                <span className="text-white/70">Reserve {formatInr(a.reserve_price_paise)}</span>
                {a.outcome === "SOLD" ? (
                  <span className="flex items-center gap-2">
                    <Badge tone="pitch">Sold</Badge> to <FranchiseChip code={a.buyer_franchise_code} /> for
                    <span className="font-display text-lg text-gold-300">{formatInr(a.final_price_paise)}</span>
                  </span>
                ) : (
                  <span className="flex items-center gap-2" title="Inferred: not in the official sold list">
                    <Badge tone="ember">Unsold</Badge>
                    <span className="text-xs text-white/45">not in the official sold list</span>
                  </span>
                )}
                {a.previous_team_code && <span className="text-xs text-white/45">2025 team: {a.previous_team_code}</span>}
              </div>
            ))}
          </div>
        )}
      </Panel>

      {(p.conflicts.length > 0 || p.possible_duplicates.length > 0) && (
        <Panel>
          <h2 className="font-display text-2xl uppercase tracking-wider">Source notes</h2>
          <ul className="mt-4 space-y-3 text-sm">
            {p.conflicts.map((c) => (
              <li key={`${c.entity_key}-${c.field}`} className="rounded-xl border border-ember-500/30 bg-ember-500/5 p-3">
                <p className="font-semibold text-orange-200">
                  Sources disagree on {c.field.replace(/_/g, " ")} {c.status === "open" && <Badge tone="ember">Open</Badge>}
                </p>
                <p className="mt-1 text-white/60">{c.observed.join(" · ")}</p>
                <p className="mt-1 text-white/50">{c.resolution_note}</p>
              </li>
            ))}
            {p.possible_duplicates.map((d) => (
              <li key={d.player_id} className="rounded-xl border border-white/10 p-3 text-white/70">
                Possible duplicate record under review:{" "}
                <Link href={`/players/${d.player_id}`} className="text-gold-300 underline underline-offset-2">
                  {d.full_name}
                </Link>{" "}
                <span className="text-xs text-white/40">(not merged)</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  );
}
