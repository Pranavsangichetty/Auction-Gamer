"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import { Badge, ErrorState, Loading, PageHeader } from "@/components/data";
import { Alert, Button, Panel, TextField } from "@/components/ui";
import { clsx } from "@/components/ui/clsx";
import type { Snapshot } from "@/lib/api/auction-types";
import type { FranchiseSeason, SeasonEntry } from "@/lib/api/catalog-types";
import { ApiError, apiFetch } from "@/lib/api/client";
import { useApi } from "@/lib/api/useApi";
import { formatInrShort } from "@/lib/format";
import { seasonPlayability } from "@/lib/solo";
import { MODE_INFO } from "@/lib/rooms";
import type { RoomMode } from "@/lib/rooms";

import { FranchiseBadge } from "./franchise";

interface SeasonRules {
  simulation_presets: Record<string, { values: Record<string, unknown>; status: string; owner_approved: boolean }>;
}

/** Season, franchise and assumption choice for creating a Solo auction or a Hybrid or Multiplayer room. */
export function SoloLobby({ mode = "SOLO" }: { mode?: RoomMode }) {
  const router = useRouter();
  const solo = mode === "SOLO";
  const info = MODE_INFO[mode];
  const seasons = useApi<SeasonEntry[]>("/seasons");
  const [year, setYear] = useState<number | null>(null);
  const [presets, setPresets] = useState<Record<number, SeasonRules["simulation_presets"]>>({});
  const [franchise, setFranchise] = useState<string | null>(null);
  const [name, setName] = useState(solo ? "My Solo auction" : `My ${mode === "HYBRID" ? "Hybrid" : "Multiplayer"} room`);
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [pending, setPending] = useState(false);

  // Presets are per season; fetch them once for every season that could be playable.
  useEffect(() => {
    if (!seasons.data) return;
    for (const s of seasons.data) {
      if (!s.has_auction || !s.simulation_eligible || s.year in presets) continue;
      apiFetch<SeasonRules>(`/seasons/${s.year}/rules`)
        .then((r) => setPresets((p) => ({ ...p, [s.year]: r.simulation_presets })))
        .catch(() => setPresets((p) => ({ ...p, [s.year]: {} })));
    }
  }, [seasons.data, presets]);

  const options = useMemo(
    () =>
      (seasons.data ?? []).map((s) => ({
        season: s,
        play: seasonPlayability(s, Object.keys(presets[s.year] ?? {})),
        loadingPresets: s.has_auction && s.simulation_eligible && !(s.year in presets),
      })),
    [seasons.data, presets],
  );
  const selected = options.find((o) => o.season.year === year) ?? null;
  const franchises = useApi<FranchiseSeason[]>(selected?.play.playable ? `/seasons/${year}/franchises` : null);
  const presetName = selected ? Object.keys(presets[selected.season.year] ?? {})[0] ?? null : null;
  const preset = presetName && selected ? presets[selected.season.year][presetName] : null;

  async function create() {
    if (pending || !selected || !franchise) return; // one creation per click, even on a slow network
    setPending(true);
    setError(null);
    try {
      const body: Record<string, unknown> = solo
        ? { name, franchise_code: franchise, season_year: selected.season.year }
        : { name, rule_mode: "SIMULATION", host_franchise_code: franchise, season_year: selected.season.year, room_mode: mode };
      if (selected.play.needsPreset) body.assumption_preset = presetName;
      const snap = await apiFetch<Snapshot>(solo ? "/auctions/solo" : "/auctions", { method: "POST", body: JSON.stringify(body) });
      router.push(solo ? `/solo/${snap.auction.id}` : `/rooms/${snap.auction.id}`);
    } catch (err) {
      // Selections stay as they were so the player can correct and retry.
      setError(err instanceof ApiError ? err : new ApiError(0, "UNKNOWN", "Something went wrong"));
      setPending(false);
    }
  }

  const ready = !!selected?.play.playable && !!franchise && name.trim().length >= 3 && (!selected.play.needsPreset || consent);

  return (
    <div>
      <PageHeader
        eyebrow={solo ? "Solo auction mode" : `${info.title} · create a room`}
        title={<>Take your seat at the <span className="gold-text">table</span></>}
      >
        {solo
          ? "You run one franchise. The other nine are run by the AI using its six personalities. The server enforces every rule and decides every bid."
          : `${info.detail} You get a room code to share once the room is created.`}
      </PageHeader>

      <div className="grid gap-6 lg:grid-cols-[1fr_1.4fr]">
        <Panel>
          <h2 className="font-display text-2xl uppercase tracking-wider">1. Season</h2>
          {seasons.loading && <Loading label="Loading seasons" />}
          {seasons.error && <ErrorState error={seasons.error} onRetry={seasons.reload} />}
          <ul className="mt-4 space-y-2">
            {options.map(({ season, play, loadingPresets }) => (
              <li key={season.year}>
                <button
                  type="button"
                  disabled={!play.playable}
                  aria-pressed={year === season.year}
                  onClick={() => {
                    setYear(season.year);
                    setFranchise(null);
                    setConsent(false);
                  }}
                  className={clsx(
                    "flex w-full items-center justify-between gap-3 rounded-xl border px-4 py-3 text-left transition",
                    year === season.year ? "border-gold-400 bg-gold-400/10" : "border-white/10 bg-arena-950/40",
                    play.playable ? "hover:border-gold-400/60" : "cursor-not-allowed opacity-50",
                  )}
                >
                  <span>
                    <span className="font-display text-2xl tracking-wider text-gold-300">{season.year}</span>
                    <span className="ml-3 text-sm text-white/60">{loadingPresets ? "Checking rules" : play.reason}</span>
                  </span>
                  <Badge tone={play.playable ? (play.needsPreset ? "gold" : "pitch") : "muted"}>
                    {play.playable ? (play.needsPreset ? "Simulation" : "Playable") : "Unavailable"}
                  </Badge>
                </button>
              </li>
            ))}
          </ul>
          {selected?.play.needsPreset && preset && (
            <div className="mt-5 rounded-xl border border-gold-400/30 bg-gold-400/5 p-4 text-sm">
              <p className="font-semibold text-gold-300">Simulation assumptions ({presetName})</p>
              <p className="mt-1 text-white/65">
                Some rules for IPL {selected.season.year} are not published by an official source. This preset fills
                them for simulation only. It is not owner-approved and results are labelled simulated.
              </p>
              <ul className="mt-2 grid grid-cols-1 gap-1 text-xs text-white/55 sm:grid-cols-2">
                {Object.entries(preset.values).map(([k, v]) => (
                  <li key={k}>
                    <span className="text-white/75">{k}</span>: {Array.isArray(v) ? `${v.length} bands` : String(v)}
                  </li>
                ))}
              </ul>
              <label className="mt-3 flex items-start gap-2">
                <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-1" />
                <span>I understand these are simulation assumptions, not official IPL rules.</span>
              </label>
            </div>
          )}
        </Panel>

        <Panel>
          <h2 className="font-display text-2xl uppercase tracking-wider">2. Your franchise</h2>
          {!selected && <p className="mt-3 text-white/55">Choose a playable season first.</p>}
          {franchises.loading && <Loading label="Loading franchises" />}
          {franchises.error && <ErrorState error={franchises.error} onRetry={franchises.reload} />}
          {franchises.data && (
            <ul className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
              {franchises.data.map((fs) => (
                <li key={fs.franchise.code}>
                  <button
                    type="button"
                    aria-pressed={franchise === fs.franchise.code}
                    onClick={() => setFranchise(fs.franchise.code)}
                    className={clsx(
                      "w-full rounded-2xl border p-3 text-left transition",
                      franchise === fs.franchise.code
                        ? "border-gold-400 bg-gold-400/10 shadow-[0_0_30px_-10px_rgb(248_205_92/0.7)]"
                        : "border-white/10 bg-arena-950/40 hover:border-white/30",
                    )}
                  >
                    <FranchiseBadge code={fs.franchise.code} />
                    <p className="mt-2 text-sm font-semibold leading-tight">{fs.franchise.name}</p>
                    <p className="text-xs text-white/55">Purse {formatInrShort(fs.remaining_purse_paise)}</p>
                    <p className="text-xs text-white/45">{fs.retained_player_count} retained</p>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="mt-6 grid gap-4 sm:grid-cols-[1fr_auto] sm:items-end">
            <TextField label={solo ? "Auction name" : "Room name"} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
            <Button disabled={!ready} pending={pending} onClick={create}>
              {solo ? "Create Solo auction" : `Create ${mode === "HYBRID" ? "Hybrid" : "Multiplayer"} room`}
            </Button>
          </div>
          {error && (
            <div className="mt-4">
              <Alert>
                {error.message} <span className="text-white/50">({error.code})</span>
              </Alert>
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}
