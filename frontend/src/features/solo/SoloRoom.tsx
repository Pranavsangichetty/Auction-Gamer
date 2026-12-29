"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { Badge, ErrorState, Loading, StatTile } from "@/components/data";
import { Alert, Button, FullScreenLoader, Panel } from "@/components/ui";
import { clsx } from "@/components/ui/clsx";
import type { AiSeats, AuctionResults, LotView, Seat, Snapshot } from "@/lib/api/auction-types";
import { ApiError, apiFetch } from "@/lib/api/client";
import { useApi } from "@/lib/api/useApi";
import { ROLE_LABEL, formatInr, formatInrShort } from "@/lib/format";
import { BLOCK_TEXT, bidBlock, hostControls } from "@/lib/solo";
import type { FeedItem } from "@/lib/solo";

import { FranchiseBadge, PERSONALITY_LABEL } from "./franchise";
import { useAuctionLive } from "./useAuctionLive";
import type { Connection } from "./useAuctionLive";

const STATUS_LABEL: Record<string, string> = {
  CREATED: "Created",
  CONFIGURING: "Setting up",
  READY: "Locked and ready",
  RUNNING: "Between players",
  PLAYER_PRESENTED: "Player presented",
  BIDDING_OPEN: "Bidding open",
  SOLD: "Sold",
  UNSOLD: "Unsold",
  PAUSED: "Paused",
  COMPLETED: "Completed",
  CANCELLED: "Cancelled",
};

function ConnectionBadge({ state }: { state: Connection }) {
  const map = {
    connecting: ["muted", "Connecting"],
    live: ["pitch", "Live"],
    reconnecting: ["ember", "Reconnecting"],
    offline: ["ember", "Offline"],
  } as const;
  const [tone, label] = map[state];
  return (
    <span role="status" aria-live="polite">
      <Badge tone={tone}>{label}</Badge>
    </span>
  );
}

function useAction(adopt: (s: Snapshot) => void) {
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const run = async (key: string, path: string) => {
    setPending(key);
    setError(null);
    try {
      adopt(await apiFetch<Snapshot>(path, { method: "POST" }));
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, "UNKNOWN", "Something went wrong"));
    } finally {
      setPending(null);
    }
  };
  return { pending, error, run };
}

export function SoloRoom({ auctionId }: { auctionId: string }) {
  const live = useAuctionLive(auctionId);
  const snap = live.snapshot;

  if (live.error && !snap) return <ErrorState error={live.error} />;
  if (!snap) return <FullScreenLoader label="Entering the auction room" />;

  const st = snap.auction.status;
  const base = `/auctions/${encodeURIComponent(auctionId)}`;
  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.3em] text-gold-300">
            Solo auction · IPL {snap.auction.season_year}
          </p>
          <h1 className="mt-1 font-display text-4xl uppercase tracking-tight">{snap.auction.name}</h1>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Badge tone="gold">{STATUS_LABEL[st] ?? st}</Badge>
            {snap.auction.rule_mode === "SIMULATION" && (
              <Badge tone="ember" title={snap.auction.assumption_preset ?? undefined}>
                Simulation rules
              </Badge>
            )}
            <span className="text-sm text-white/55">
              You are <FranchiseBadge code={snap.you.franchise_code} size="sm" />
            </span>
          </div>
        </div>
        <ConnectionBadge state={live.connection} />
      </header>
      {live.connection === "reconnecting" && (
        <Alert tone="info">Connection lost. Reconnecting; the auction state will refresh automatically.</Alert>
      )}
      {(st === "CREATED" || st === "CONFIGURING" || st === "READY") && <Setup snap={snap} base={base} adopt={live.adopt} />}
      {st !== "CREATED" && st !== "CONFIGURING" && st !== "READY" && st !== "COMPLETED" && (
        <Arena snap={snap} base={base} feed={live.feed} adopt={live.adopt} />
      )}
      {st === "COMPLETED" && <Results base={base} snap={snap} />}
      {st === "CANCELLED" && <Alert>This auction was cancelled.</Alert>}
    </div>
  );
}

// Setup ---------------------------------------------------------------------------------

function Setup({ snap, base, adopt }: { snap: Snapshot; base: string; adopt: (s: Snapshot) => void }) {
  const ai = useApi<AiSeats>(snap.you.is_host ? `${base}/ai/seats` : null);
  const action = useAction(adopt);
  const controls = hostControls(snap);
  const personalities = new Map((ai.data?.seats ?? []).map((s) => [s.franchise_code, s]));
  const assumed = snap.rules.filter((r) => r.status === "SIMULATION_ASSUMPTION");

  return (
    <div className="grid gap-6 lg:grid-cols-[1.6fr_1fr]">
      <Panel>
        <h2 className="font-display text-2xl uppercase tracking-wider">The ten franchises</h2>
        {ai.loading && <Loading label="Loading AI personalities" />}
        <ul className="mt-4 grid gap-3 sm:grid-cols-2">
          {snap.participants.map((p) => {
            const persona = personalities.get(p.franchise_code);
            return (
              <li
                key={p.seat}
                className={clsx(
                  "flex items-center gap-3 rounded-2xl border p-3",
                  p.is_you ? "border-gold-400 bg-gold-400/10" : "border-white/10 bg-arena-950/40",
                )}
              >
                <FranchiseBadge code={p.franchise_code} />
                <div className="min-w-0">
                  <p className="truncate font-semibold">{p.franchise_name}</p>
                  <p className="text-xs text-white/55">
                    {p.participant_type === "HUMAN"
                      ? `You${p.display_name ? ` (${p.display_name})` : ""}`
                      : persona?.personality
                        ? `AI · ${PERSONALITY_LABEL[persona.personality] ?? persona.personality}`
                        : "AI"}
                  </p>
                </div>
              </li>
            );
          })}
        </ul>
      </Panel>
      <Panel>
        <h2 className="font-display text-2xl uppercase tracking-wider">Readiness</h2>
        {snap.readiness ? (
          <ul className="mt-3 space-y-2 text-sm">
            {snap.readiness.map((c) => (
              <li key={c.name} className="flex gap-2">
                <span aria-hidden className={c.ok ? "text-pitch-400" : "text-ember-500"}>
                  {c.ok ? "✔" : "✖"}
                </span>
                <span>
                  {c.detail}
                  <span className="sr-only">{c.ok ? " (passed)" : " (failed)"}</span>
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-sm text-white/60">Seats and rules are locked. Start when you are ready.</p>
        )}
        {assumed.length > 0 && (
          <p className="mt-4 text-xs text-white/55">
            Simulation assumptions in use: {assumed.map((r) => r.key).join(", ")}. They are not official IPL rules.
          </p>
        )}
        {snap.you.is_host ? (
          <div className="mt-6 flex flex-wrap gap-3">
            {snap.auction.status === "CONFIGURING" && (
              <Button disabled={!controls.lock} pending={action.pending === "lock"} onClick={() => action.run("lock", `${base}/lock`)}>
                Lock auction
              </Button>
            )}
            {controls.start && (
              <Button pending={action.pending === "start"} onClick={() => action.run("start", `${base}/start`)}>
                Start auction
              </Button>
            )}
          </div>
        ) : (
          <p className="mt-6 text-sm text-white/55">Only the host can lock and start this auction.</p>
        )}
        {action.error && (
          <div className="mt-4">
            <Alert>{action.error.message}</Alert>
          </div>
        )}
      </Panel>
    </div>
  );
}

// Arena ---------------------------------------------------------------------------------

function useCountdown(deadline: string | null, serverTime: string) {
  // Display only: the server clock closes lots. The offset aligns this tab with server time.
  const offset = useMemo(() => new Date(serverTime).getTime() - Date.now(), [serverTime]);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!deadline) return;
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, [deadline]);
  if (!deadline) return null;
  return Math.max(0, Math.ceil((new Date(deadline).getTime() - (now + offset)) / 1000));
}

function LotCard({ lot, status, serverTime }: { lot: LotView; status: string; serverTime: string }) {
  const seconds = useCountdown(status === "BIDDING_OPEN" ? lot.deadline_at : null, serverTime);
  return (
    <Panel className="bg-gradient-to-br from-arena-900/90 to-arena-950/90">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="text-xs font-semibold uppercase tracking-[0.3em] text-white/50">
          Lot {lot.lot_number}
          {lot.round > 1 ? ` · Round ${lot.round}` : ""}
        </p>
        {seconds !== null && (
          <span aria-label={`${seconds} seconds left on the server clock`} className={clsx("font-display text-3xl", seconds <= 5 ? "text-ember-500" : "text-white/80")}>
            {seconds}s
          </span>
        )}
      </div>
      <h2 className="mt-2 font-display text-5xl uppercase leading-none tracking-tight sm:text-6xl">{lot.player_name}</h2>
      <div className="mt-3 flex flex-wrap gap-2">
        <Badge tone="gold">{lot.role ? (ROLE_LABEL[lot.role] ?? lot.role) : "Role not published"}</Badge>
        <Badge tone={lot.is_overseas ? "sky" : "muted"}>{lot.is_overseas ? "Overseas" : "Indian"}</Badge>
        {lot.country && <Badge>{lot.country}</Badge>}
      </div>
      <div className="mt-6 grid gap-4 sm:grid-cols-3">
        <StatTile label="Base price" value={formatInrShort(lot.reserve_price_paise)} />
        <div className="rounded-2xl border border-gold-400/40 bg-gold-400/10 p-4 sm:col-span-2">
          <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-gold-300">Current bid</p>
          <div className="mt-1 flex flex-wrap items-center gap-3">
            <p aria-live="polite" className="font-display text-4xl tracking-tight text-white">
              {lot.current_bid_paise === null ? "No bids yet" : formatInr(lot.current_bid_paise)}
            </p>
            {lot.leading_franchise_code && <FranchiseBadge code={lot.leading_franchise_code} />}
          </div>
          <p className="mt-1 text-xs text-white/55">{lot.bid_count} bids</p>
        </div>
      </div>
    </Panel>
  );
}

function BidPanel({ snap, base, me }: { snap: Snapshot; base: string; me: Seat | undefined }) {
  const lot = snap.current_lot;
  const [passed, setPassed] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<{ tone: "error" | "info"; text: string } | null>(null);
  const block = bidBlock(snap, passed);
  useEffect(() => setMessage(null), [lot?.lot_id]);

  async function placeBid() {
    if (!lot || lot.next_bid_paise === null) return;
    setPending(true);
    setMessage(null);
    try {
      await apiFetch(`${base}/lots/${lot.lot_id}/bids`, {
        method: "POST",
        body: JSON.stringify({
          amount_paise: lot.next_bid_paise,
          expected_lot_version: lot.version,
          idempotency_key: crypto.randomUUID().replace(/-/g, ""),
        }),
      });
      setMessage({ tone: "info", text: `Bid of ${formatInr(lot.next_bid_paise)} accepted` });
    } catch (err) {
      const e = err instanceof ApiError ? err : null;
      setMessage({ tone: "error", text: e ? `Bid rejected: ${e.message} (${e.code})` : "Bid failed" });
    } finally {
      setPending(false);
    }
  }

  return (
    <Panel>
      <h2 className="font-display text-2xl uppercase tracking-wider">Your paddle</h2>
      {me?.balance && (
        <dl className="mt-3 grid grid-cols-3 gap-2 text-sm">
          <div>
            <dt className="text-white/50">Purse</dt>
            <dd className="font-semibold">{formatInrShort(me.balance.remaining_purse_paise)}</dd>
          </div>
          <div>
            <dt className="text-white/50">Squad</dt>
            <dd className="font-semibold">{me.balance.squad_count}</dd>
          </div>
          <div>
            <dt className="text-white/50">Overseas</dt>
            <dd className="font-semibold">{me.balance.overseas_count}</dd>
          </div>
        </dl>
      )}
      <Button className="mt-5 w-full text-2xl" disabled={block !== null} pending={pending} onClick={placeBid}>
        {lot?.next_bid_paise != null ? `Bid ${formatInrShort(lot.next_bid_paise)}` : "Bid"}
      </Button>
      <Button
        variant="ghost"
        className="mt-3 w-full"
        disabled={!lot || block === "NOT_OPEN" || block === "PASSED" || block === "NOT_SEATED"}
        onClick={() => lot && setPassed(lot.lot_id)}
      >
        Pass on this player
      </Button>
      <p className="mt-2 text-xs text-white/45">
        Passing only stops you bidding on this player in this tab; the server has no pass action.
      </p>
      {block && <p className="mt-3 text-sm text-white/65">{BLOCK_TEXT[block]}</p>}
      {message && (
        <div className="mt-3">
          <Alert tone={message.tone}>{message.text}</Alert>
        </div>
      )}
    </Panel>
  );
}

function Feed({ feed }: { feed: FeedItem[] }) {
  return (
    <Panel>
      <h2 className="font-display text-2xl uppercase tracking-wider">Bid feed</h2>
      <p className="text-xs text-white/45">Live since you opened this page.</p>
      {feed.length === 0 ? (
        <p className="mt-3 text-sm text-white/55">No bids yet.</p>
      ) : (
        <ol aria-live="polite" className="mt-3 max-h-80 space-y-2 overflow-y-auto pr-1">
          {feed.map((f) => (
            <li key={f.sequence} className="flex items-center justify-between gap-3 rounded-xl bg-arena-950/50 px-3 py-2 text-sm">
              <span className="flex items-center gap-2">
                <FranchiseBadge code={f.franchise_code} size="sm" />
                <span className={f.kind === "bid" ? "" : "font-semibold text-gold-300"}>
                  {f.kind === "bid" ? (f.participant_type === "AI" ? "AI bid" : "Your bid") : f.text}
                </span>
              </span>
              {f.amount_paise !== null && <span className="font-display text-lg">{formatInrShort(f.amount_paise)}</span>}
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}

function Arena({ snap, base, feed, adopt }: { snap: Snapshot; base: string; feed: FeedItem[]; adopt: (s: Snapshot) => void }) {
  const controls = hostControls(snap);
  const action = useAction(adopt);
  const me = snap.participants.find((p) => p.is_you);
  const lot = snap.current_lot;
  const st = snap.auction.status;
  const showLot = lot && (st === "PLAYER_PRESENTED" || st === "BIDDING_OPEN" || st === "SOLD" || st === "UNSOLD" || st === "PAUSED");

  return (
    <div className="grid gap-6 lg:grid-cols-[1.6fr_1fr]">
      <div className="space-y-6">
        {showLot ? (
          <LotCard lot={lot} status={st} serverTime={snap.server_time} />
        ) : (
          <Panel>
            <p className="font-display text-3xl uppercase tracking-wider text-white/80">Waiting for the next player</p>
            <p className="mt-2 text-sm text-white/55">{snap.lots.queued ?? 0} players remain in this round.</p>
          </Panel>
        )}
        {snap.you.is_host && (
          <Panel>
            <h2 className="font-display text-2xl uppercase tracking-wider">Auctioneer controls</h2>
            <div className="mt-4 flex flex-wrap gap-3">
              {controls.present && (
                <Button pending={action.pending === "present"} onClick={() => action.run("present", `${base}/lots/present`)}>
                  Present next player
                </Button>
              )}
              {controls.open && lot && (
                <Button pending={action.pending === "open"} onClick={() => action.run("open", `${base}/lots/${lot.lot_id}/open`)}>
                  Open bidding
                </Button>
              )}
              {controls.nextRound && (
                <Button variant="ghost" pending={action.pending === "round"} onClick={() => action.run("round", `${base}/rounds/next`)}>
                  Re-run unsold players
                </Button>
              )}
              {controls.complete && (
                <Button variant="ghost" pending={action.pending === "complete"} onClick={() => action.run("complete", `${base}/complete`)}>
                  Finish auction
                </Button>
              )}
              {controls.pause && (
                <Button variant="ghost" pending={action.pending === "pause"} onClick={() => action.run("pause", `${base}/pause`)}>
                  Pause
                </Button>
              )}
              {controls.resume && (
                <Button pending={action.pending === "resume"} onClick={() => action.run("resume", `${base}/resume`)}>
                  Resume
                </Button>
              )}
            </div>
            {st === "BIDDING_OPEN" && (
              <p className="mt-3 text-sm text-white/55">The server clock closes this lot when bidding stops.</p>
            )}
            {action.error && (
              <div className="mt-3">
                <Alert>{action.error.message}</Alert>
              </div>
            )}
          </Panel>
        )}
        <Standings seats={snap.participants} />
      </div>
      <div className="space-y-6">
        <BidPanel snap={snap} base={base} me={me} />
        <Feed feed={feed} />
      </div>
    </div>
  );
}

function Standings({ seats }: { seats: Seat[] }) {
  return (
    <Panel>
      <h2 className="font-display text-2xl uppercase tracking-wider">Franchise purses</h2>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[28rem] text-sm">
          <thead className="text-left text-[11px] uppercase tracking-[0.2em] text-white/45">
            <tr>
              <th className="py-2">Franchise</th>
              <th>Purse</th>
              <th>Spent</th>
              <th>Squad</th>
              <th>Overseas</th>
            </tr>
          </thead>
          <tbody>
            {seats.map((s) => (
              <tr key={s.seat} className={clsx("border-t border-white/5", s.is_you && "bg-gold-400/5")}>
                <td className="py-2">
                  <span className="flex items-center gap-2">
                    <FranchiseBadge code={s.franchise_code} size="sm" />
                    {s.is_you && <span className="text-xs text-gold-300">You</span>}
                  </span>
                </td>
                <td>{formatInrShort(s.balance?.remaining_purse_paise)}</td>
                <td>{formatInrShort(s.balance?.spent_paise)}</td>
                <td>{s.balance?.squad_count ?? "—"}</td>
                <td>{s.balance?.overseas_count ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

// Results -------------------------------------------------------------------------------

function Results({ base, snap }: { base: string; snap: Snapshot }) {
  const res = useApi<AuctionResults>(`${base}/results`);
  if (res.loading) return <Loading label="Loading results" />;
  if (res.error) return <ErrorState error={res.error} onRetry={res.reload} />;
  if (!res.data) return null;
  const sold = res.data.results.filter((r) => r.outcome === "SOLD");
  const soldIds = new Set(sold.map((r) => r.player_id));
  const unsold = [...new Map(res.data.results.filter((r) => r.outcome === "UNSOLD" && !soldIds.has(r.player_id)).map((r) => [r.player_id, r])).values()];
  const mine = snap.you.franchise_code;

  return (
    <div className="space-y-6">
      <Alert tone="info">
        Auction complete. These outcomes come from this simulated game, not from the real IPL auction.
      </Alert>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {[...res.data.franchises]
          .sort((a, b) => (a.franchise_code === mine ? -1 : b.franchise_code === mine ? 1 : a.franchise_code.localeCompare(b.franchise_code)))
          .map((f) => {
            const bought = sold.filter((r) => r.franchise_code === f.franchise_code);
            return (
              <Panel key={f.franchise_code} className={f.franchise_code === mine ? "border-gold-400/60" : undefined}>
                <div className="flex items-center justify-between">
                  <FranchiseBadge code={f.franchise_code} />
                  {f.franchise_code === mine && <Badge tone="gold">Your franchise</Badge>}
                </div>
                <dl className="mt-4 grid grid-cols-2 gap-2 text-sm">
                  <div><dt className="text-white/50">Spent</dt><dd className="font-semibold">{formatInrShort(f.spent_paise)}</dd></div>
                  <div><dt className="text-white/50">Remaining</dt><dd className="font-semibold">{formatInrShort(f.remaining_purse_paise)}</dd></div>
                  <div><dt className="text-white/50">Squad size</dt><dd className="font-semibold">{f.squad_count}</dd></div>
                  <div><dt className="text-white/50">Overseas</dt><dd className="font-semibold">{f.overseas_count}</dd></div>
                </dl>
                <h3 className="mt-4 text-xs font-semibold uppercase tracking-[0.2em] text-white/50">Bought here ({bought.length})</h3>
                {bought.length === 0 ? (
                  <p className="mt-1 text-sm text-white/45">No purchases</p>
                ) : (
                  <ul className="mt-1 space-y-1 text-sm">
                    {bought.map((r) => (
                      <li key={r.player_id} className="flex justify-between gap-2">
                        <span>{r.player_name}</span>
                        <span className="text-white/70">{formatInrShort(r.price_paise)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
            );
          })}
      </div>
      <Panel>
        <h2 className="font-display text-2xl uppercase tracking-wider">Unsold players ({unsold.length})</h2>
        {unsold.length === 0 ? (
          <p className="mt-2 text-sm text-white/55">Every presented player was sold.</p>
        ) : (
          <ul className="mt-3 grid gap-1 text-sm sm:grid-cols-2 lg:grid-cols-3">
            {unsold.map((r) => (
              <li key={r.player_id}>{r.player_name}</li>
            ))}
          </ul>
        )}
      </Panel>
      <Link href="/solo" className="inline-block text-sm text-gold-300 underline underline-offset-2">
        Start another Solo auction
      </Link>
    </div>
  );
}
