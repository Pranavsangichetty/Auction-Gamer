"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { Badge, EmptyState, Loading, StatTile } from "@/components/data";
import { Alert, Button, Panel } from "@/components/ui";
import { clsx } from "@/components/ui/clsx";
import type { Snapshot } from "@/lib/api/auction-types";
import { ApiError, apiFetch } from "@/lib/api/client";
import { useApi } from "@/lib/api/useApi";
import { ROLE_LABEL, formatInr, formatInrShort } from "@/lib/format";
import {
  OUTCOMES,
  OUTCOME_LABEL,
  RULE_STATUS_LABEL,
  countByOutcome,
  groupChecks,
  orderFranchises,
  playersWith,
  resultsView,
  roleRows,
  roomPath,
  ruleLabel,
  spentShare,
} from "@/lib/results";
import type { FinalFranchise, FinalResults, PlayerOutcome, SquadPlayer } from "@/lib/results";

import { FranchiseBadge } from "../solo/franchise";

const MODE_LABEL: Record<string, string> = { SOLO: "Solo", HYBRID: "Hybrid", MULTIPLAYER: "Multiplayer" };
const roleLabel = (role: string | null) => (role ? (ROLE_LABEL[role] ?? role) : "Role not recorded");

export function ResultsDashboard({ auctionId }: { auctionId: string }) {
  const base = `/auctions/${encodeURIComponent(auctionId)}`;
  const res = useApi<FinalResults>(`${base}/final-results`);
  // Only used to highlight the viewer's own franchise; the results never depend on it.
  const me = useApi<Snapshot>(res.data ? `${base}/state` : null);
  const view = resultsView(res.loading, res.error, res.data);

  if (view.kind === "loading") return <Loading label="Loading final results" />;
  if (view.kind === "ready") return <Dashboard data={view.data} mine={me.data?.you?.franchise_code ?? null} isHost={me.data?.you?.is_host ?? false} />;

  const back = (
    <Link href="/play" className="text-sm text-gold-300 underline underline-offset-2">
      Back to play
    </Link>
  );
  const room = (
    <Link href={`/rooms/${encodeURIComponent(auctionId)}`} className="text-sm text-gold-300 underline underline-offset-2">
      Return to the auction room
    </Link>
  );
  const notice = {
    not_final: ["Results are not final yet", "The auction is still in progress. Final squads appear here once the host completes it.", room],
    cancelled: ["Auction cancelled", "This auction was cancelled, so it has no final results. Players sold before cancellation remain visible in the auction room.", room],
    not_found: ["Auction not found", "This auction does not exist or you are not a member of it.", back],
    signed_out: ["Session expired", "Your session has ended. Sign in again to view these results.", <Link key="l" href={`/login?next=${encodeURIComponent(`/auctions/${auctionId}/results`)}`} className="text-sm text-gold-300 underline underline-offset-2">Sign in</Link>],
    empty: ["No results available", "The server returned no result data for this auction.", back],
    error: ["Could not load results", view.kind === "error" ? view.message : "", null],
  }[view.kind];
  const [title, body, link] = notice;
  return (
    <div role={view.kind === "error" ? "alert" : "status"} data-results-state={view.kind} className="space-y-4">
      <EmptyState title={title as string}>{body as string}</EmptyState>
      <div className="flex flex-wrap items-center justify-center gap-4">
        {view.kind === "error" && (
          <Button variant="ghost" className="px-4 py-2 text-sm" onClick={res.reload}>
            Try again
          </Button>
        )}
        {link}
      </div>
    </div>
  );
}

function Dashboard({ data, mine, isHost }: { data: FinalResults; mine: string | null; isHost: boolean }) {
  const s = data.summary;
  const franchises = useMemo(() => orderFranchises(data.franchises, mine), [data.franchises, mine]);
  // Until the user picks a franchise, show their own (known once /state loads) or the first.
  const [selected, setSelected] = useState<string | null>(null);
  const current = franchises.find((f) => f.franchise_code === (selected ?? mine)) ?? franchises[0];
  const integrityOk = Object.values(data.integrity).every(Boolean);

  return (
    <div className="space-y-6" data-results-state="ready">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.3em] text-gold-300">
            IPL {s.season_year} · {s.room_mode ? MODE_LABEL[s.room_mode] : "Auction"} · Final results
          </p>
          <h1 className="mt-2 font-display text-4xl uppercase tracking-tight sm:text-5xl">{s.name}</h1>
          <p className="mt-2 text-sm text-white/60">
            Completed {s.completed_at ? new Date(s.completed_at).toLocaleString("en-IN") : "(time not recorded)"} · Ruleset {s.ruleset_code} v{s.ruleset_version}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Badge tone="pitch">Completed</Badge>
          <Badge tone={s.all_squads_valid ? "pitch" : "ember"}>{s.all_squads_valid ? "All squads valid" : "Some squads invalid"}</Badge>
          {s.rule_mode === "SIMULATION" && <Badge tone="gold">Simulation rules</Badge>}
        </div>
      </header>

      <Alert tone="info">
        These outcomes come from this simulated game, not from the real IPL auction.
        {s.simulation_assumptions.length > 0 && ` Simulation assumptions used: ${s.simulation_assumptions.map(ruleLabel).join(", ")}.`}
      </Alert>
      {!integrityOk && (
        <Alert>The server reported an integrity mismatch between sales and squads. Treat these results with caution.</Alert>
      )}

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <StatTile label="Sold" value={s.players_sold} />
        <StatTile label="Unsold" value={s.players_unsold} />
        <StatTile label="Withdrawn" value={s.players_withdrawn} />
        <StatTile label="Never presented" value={s.players_not_presented} />
        <StatTile label="Presented" value={s.players_presented} hint={`of ${s.players_in_pool} in the pool`} />
        <StatTile label="Total spend" value={formatInrShort(s.total_expenditure_paise)} />
      </div>

      <Panel className="!p-4 sm:!p-6">
        <h2 className="font-display text-2xl uppercase tracking-wider">Franchises</h2>
        <div role="tablist" aria-label="Franchises" className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-5">
          {franchises.map((f) => (
            <FranchiseTile key={f.franchise_code} f={f} mine={f.franchise_code === mine} active={f.franchise_code === current?.franchise_code} onSelect={() => setSelected(f.franchise_code)} />
          ))}
        </div>
      </Panel>

      {current && <SquadViewer f={current} mine={current.franchise_code === mine} />}
      <TournamentEntry auctionId={s.auction_id} isHost={isHost} />
      <PlayerOutcomes data={data} />

      <div className="flex flex-wrap gap-4 text-sm">
        <Link href={roomPath(s.auction_id, s.room_mode)} className="text-gold-300 underline underline-offset-2">
          Back to the auction room
        </Link>
        <Link href="/play" className="text-gold-300 underline underline-offset-2">
          Start another auction
        </Link>
      </div>
    </div>
  );
}

function TournamentEntry({ auctionId, isHost }: { auctionId: string; isHost: boolean }) {
  const path = `/auctions/${encodeURIComponent(auctionId)}/tournament`;
  const existing = useApi<{ tournament: { id: string; status: string } }>(path);
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (existing.loading) return null;
  const id = existing.data?.tournament.id;
  const missing = existing.error?.code === "TOURNAMENT_NOT_FOUND";
  async function create() {
    setPending(true);
    setError(null);
    try {
      const t = await apiFetch<{ tournament: { id: string } }>(path, { method: "POST" });
      router.push(`/tournaments/${encodeURIComponent(t.tournament.id)}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
      setPending(false);
    }
  }
  return (
    <Panel className="!p-4 sm:!p-6">
      <div className="flex flex-wrap items-center justify-between gap-4" data-tournament-entry={id ? "exists" : missing ? "none" : "error"}>
        <div>
          <h2 className="font-display text-2xl uppercase tracking-wider">Tournament</h2>
          <p className="mt-1 text-sm text-white/60">
            {id
              ? "These squads are competing in a tournament."
              : missing
                ? isHost
                  ? "Take these ten squads into a double round robin tournament."
                  : "The host has not created a tournament for this auction yet."
                : "The tournament could not be loaded."}
          </p>
        </div>
        {id ? (
          <Link href={`/tournaments/${encodeURIComponent(id)}`} className="text-gold-300 underline underline-offset-2">
            View tournament
          </Link>
        ) : missing && isHost ? (
          <Button pending={pending} onClick={() => void create()}>
            Create tournament
          </Button>
        ) : null}
      </div>
      {error && <div className="mt-3"><Alert>{error}</Alert></div>}
    </Panel>
  );
}

function FranchiseTile({ f, mine, active, onSelect }: { f: FinalFranchise; mine: boolean; active: boolean; onSelect: () => void }) {
  const valid = f.validation.status === "VALID";
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      data-franchise={f.franchise_code}
      onClick={onSelect}
      className={clsx(
        "rounded-2xl border p-3 text-left transition focus-visible:outline-2 focus-visible:outline-gold-400",
        active ? "border-gold-400/70 bg-gold-400/10" : "border-white/10 bg-arena-950/60 hover:bg-white/5",
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <FranchiseBadge code={f.franchise_code} size="sm" />
        <span className={clsx("size-2.5 rounded-full", valid ? "bg-pitch-400" : "bg-ember-500")} title={valid ? "Squad valid" : "Squad invalid"} />
      </div>
      <p className="mt-2 text-xs text-white/55">{mine ? "You" : f.controller.participant_type === "AI" ? "AI" : (f.controller.display_name ?? "Human")}</p>
      <p className="font-semibold">{formatInrShort(f.spent_paise)} spent</p>
      <p className="text-xs text-white/55">
        {f.squad_count} players · {f.overseas_count} overseas
      </p>
      <div className="mt-2 h-1 overflow-hidden rounded-full bg-white/10" aria-hidden>
        <div className="h-full bg-gold-400" style={{ width: `${spentShare(f)}%` }} />
      </div>
    </button>
  );
}

function SquadViewer({ f, mine }: { f: FinalFranchise; mine: boolean }) {
  const retained = f.squad.filter((p) => p.source === "CARRY_OVER");
  return (
    <Panel className={clsx("!p-4 sm:!p-6", mine && "border-gold-400/60")}>
      <div className="flex flex-wrap items-center gap-4" data-squad={f.franchise_code}>
        <FranchiseBadge code={f.franchise_code} size="lg" />
        <div className="min-w-0">
          <h2 className="font-display text-3xl uppercase tracking-wider">{f.franchise_name}</h2>
          <p className="text-sm text-white/60">
            {f.controller.participant_type === "AI" ? "Controlled by AI" : `Controlled by ${mine ? "you" : (f.controller.display_name ?? "a human player")}`}
          </p>
        </div>
        {mine && <Badge tone="gold">Your franchise</Badge>}
      </div>

      <div className="mt-5 grid grid-cols-2 gap-3 md:grid-cols-5">
        <StatTile label="Auction purse" value={formatInrShort(f.starting_purse_paise)} />
        <StatTile label="Spent" value={formatInrShort(f.spent_paise)} />
        <StatTile label="Remaining" value={formatInrShort(f.remaining_purse_paise)} />
        <StatTile label="Squad size" value={f.squad_count} hint={`${f.retained_count} retained · ${f.purchased_count} bought`} />
        <StatTile label="Overseas" value={f.overseas_count} />
      </div>

      <div className="mt-5 grid gap-6 lg:grid-cols-[2fr_1fr]">
        <div className="min-w-0 space-y-5">
          <PlayerTable title={`Bought at this auction (${f.purchased_players.length})`} players={f.purchased_players} empty="No players bought at this auction." />
          <PlayerTable title={`Retained before the auction (${retained.length})`} players={retained} empty="No retained players." priceLabel="Contract" />
        </div>
        <div className="space-y-5">
          <section>
            <h3 className="text-xs font-semibold uppercase tracking-[0.2em] text-white/50">Role distribution</h3>
            <ul className="mt-2 space-y-1 text-sm">
              {roleRows(f.role_distribution).map(([role, n]) => (
                <li key={role} className="flex justify-between">
                  <span>{role === "UNKNOWN" ? "Role not recorded" : roleLabel(role)}</span>
                  <span className="font-semibold">{n}</span>
                </li>
              ))}
            </ul>
          </section>
          <Validation f={f} />
        </div>
      </div>
    </Panel>
  );
}

function PlayerTable({ title, players, empty, priceLabel = "Price" }: { title: string; players: SquadPlayer[]; empty: string; priceLabel?: string }) {
  return (
    <section>
      <h3 className="text-xs font-semibold uppercase tracking-[0.2em] text-white/50">{title}</h3>
      {players.length === 0 ? (
        <p className="mt-2 text-sm text-white/45">{empty}</p>
      ) : (
        <div className="mt-2 max-h-80 overflow-auto rounded-xl border border-white/10">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-arena-900 text-left text-xs uppercase tracking-wider text-white/50">
              <tr>
                <th className="px-3 py-2">Player</th>
                <th className="px-3 py-2">Role</th>
                <th className="hidden px-3 py-2 sm:table-cell">Country</th>
                <th className="px-3 py-2 text-right">{priceLabel}</th>
              </tr>
            </thead>
            <tbody>
              {players.map((p) => (
                <tr key={p.player_id} className="border-t border-white/5">
                  <td className="px-3 py-2">
                    {p.player_name} {p.is_overseas && <Badge tone="sky">Overseas</Badge>}
                  </td>
                  <td className="px-3 py-2 text-white/70">{roleLabel(p.role)}</td>
                  <td className="hidden px-3 py-2 text-white/70 sm:table-cell">{p.country ?? "Not recorded"}</td>
                  <td className="px-3 py-2 text-right font-semibold">{p.price_paise === null ? "Not published" : formatInrShort(p.price_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

const CHECK_STYLE = {
  FAIL: { label: "Failed", tone: "ember" as const },
  PASS: { label: "Passed", tone: "pitch" as const },
  UNAVAILABLE: { label: "Rule unavailable for this season", tone: "muted" as const },
};

function Validation({ f }: { f: FinalFranchise }) {
  const groups = groupChecks(f.validation);
  return (
    <section data-validation={f.validation.status}>
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-xs font-semibold uppercase tracking-[0.2em] text-white/50">Squad validation</h3>
        <Badge tone={f.validation.status === "VALID" ? "pitch" : "ember"}>{f.validation.status === "VALID" ? "Valid" : "Invalid"}</Badge>
      </div>
      {(["FAIL", "PASS", "UNAVAILABLE"] as const).map((status) =>
        groups[status].length === 0 ? null : (
          <div key={status} className="mt-3" data-check-group={status}>
            <Badge tone={CHECK_STYLE[status].tone}>{CHECK_STYLE[status].label}</Badge>
            <ul className="mt-1 space-y-1 text-sm">
              {groups[status].map((c) => (
                <li key={c.rule}>
                  <span className="font-semibold">{ruleLabel(c.rule)}</span>
                  <span className="text-white/60"> · {c.detail}</span>
                  {c.rule_status && <span className="text-white/40"> ({RULE_STATUS_LABEL[c.rule_status] ?? c.rule_status})</span>}
                </li>
              ))}
            </ul>
          </div>
        ),
      )}
      {f.validation.observations.length > 0 && (
        <div className="mt-3" data-check-group="ADVISORY">
          <Badge tone="gold">Advisory notes</Badge>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-white/70">
            {f.validation.observations.map((o) => (
              <li key={o}>{o}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function PlayerOutcomes({ data }: { data: FinalResults }) {
  const [outcome, setOutcome] = useState<PlayerOutcome>("SOLD");
  const [query, setQuery] = useState("");
  const counts = countByOutcome(data.players);
  const rows = playersWith(data.players, outcome, query);
  const shown = rows.slice(0, 200);
  return (
    <Panel className="!p-4 sm:!p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-display text-2xl uppercase tracking-wider">Player outcomes</h2>
        <input
          type="search"
          aria-label="Search players"
          placeholder="Search players"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="w-full rounded-xl border border-white/10 bg-arena-950/70 px-3 py-2 text-sm outline-none focus:border-gold-400 sm:w-64"
        />
      </div>
      <div role="tablist" aria-label="Outcome" className="mt-4 flex flex-wrap gap-2">
        {OUTCOMES.map((o) => (
          <button
            key={o}
            type="button"
            role="tab"
            aria-selected={o === outcome}
            data-outcome={o}
            onClick={() => setOutcome(o)}
            className={clsx("rounded-full border px-3 py-1 text-sm", o === outcome ? "border-gold-400/70 bg-gold-400/15 text-gold-300" : "border-white/15 text-white/70 hover:bg-white/5")}
          >
            {OUTCOME_LABEL[o]} ({counts[o]})
          </button>
        ))}
      </div>
      {rows.length === 0 ? (
        <p className="mt-4 text-sm text-white/50">No players in this category{query ? " match your search" : ""}.</p>
      ) : (
        <div className="mt-4 max-h-[28rem] overflow-auto rounded-xl border border-white/10">
          <table className="w-full text-sm" data-outcome-table={outcome}>
            <thead className="sticky top-0 bg-arena-900 text-left text-xs uppercase tracking-wider text-white/50">
              <tr>
                <th className="px-3 py-2">Player</th>
                <th className="hidden px-3 py-2 sm:table-cell">Role</th>
                {outcome === "SOLD" && <th className="px-3 py-2">Bought by</th>}
                {outcome === "SOLD" && <th className="px-3 py-2 text-right">Price</th>}
                {outcome !== "SOLD" && <th className="px-3 py-2">Country</th>}
              </tr>
            </thead>
            <tbody>
              {shown.map((p) => (
                <tr key={p.player_id} className="border-t border-white/5">
                  <td className="px-3 py-2">
                    {p.player_name} {p.is_overseas && <Badge tone="sky">Overseas</Badge>}
                    {p.round > 1 && <span className="ml-1 text-xs text-white/45">round {p.round}</span>}
                  </td>
                  <td className="hidden px-3 py-2 text-white/70 sm:table-cell">{roleLabel(p.role)}</td>
                  {outcome === "SOLD" && (
                    <td className="px-3 py-2">
                      <FranchiseBadge code={p.franchise_code} size="sm" />
                    </td>
                  )}
                  {outcome === "SOLD" && <td className="px-3 py-2 text-right font-semibold" title={formatInr(p.price_paise)}>{formatInrShort(p.price_paise)}</td>}
                  {outcome !== "SOLD" && <td className="px-3 py-2 text-white/70">{p.country ?? "Not recorded"}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > shown.length && <p className="mt-2 text-xs text-white/50">Showing the first {shown.length} of {rows.length}. Search to narrow the list.</p>}
    </Panel>
  );
}
