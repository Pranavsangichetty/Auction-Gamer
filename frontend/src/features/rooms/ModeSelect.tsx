import Link from "next/link";

import { PageHeader } from "@/components/data";
import { MODE_INFO } from "@/lib/rooms";
import type { RoomMode } from "@/lib/rooms";

const ACTIONS: Record<RoomMode, { href: string; label: string; seats: string }[]> = {
  SOLO: [{ href: "/solo", label: "Play Solo", seats: "1 human · 9 AI" }],
  HYBRID: [{ href: "/rooms/new?mode=HYBRID", label: "Create Hybrid room", seats: "2 to 9 humans · AI fills the rest" }],
  MULTIPLAYER: [{ href: "/rooms/new?mode=MULTIPLAYER", label: "Create Multiplayer room", seats: "10 humans · no AI" }],
};

/** Entry point: choose how to play. Solo keeps its existing route. */
export function ModeSelect() {
  return (
    <div>
      <PageHeader eyebrow="Choose your auction" title={<>Ten franchises. <span className="gold-text">One gavel.</span></>}>
        Every auction seats all ten franchises. Decide who runs them: you and the AI, you and your friends or a full
        room of humans.
      </PageHeader>
      <ul className="grid gap-6 md:grid-cols-3">
        {(Object.keys(MODE_INFO) as RoomMode[]).map((mode) => (
          <li key={mode} className="flex flex-col rounded-3xl border border-white/10 bg-gradient-to-b from-arena-900/90 to-arena-950/90 p-6">
            <p className="text-xs font-semibold uppercase tracking-[0.3em] text-gold-300">{ACTIONS[mode][0].seats}</p>
            <h2 className="mt-2 font-display text-3xl uppercase tracking-wider">{MODE_INFO[mode].title}</h2>
            <p className="mt-1 font-semibold text-white/80">{MODE_INFO[mode].tagline}</p>
            <p className="mt-3 flex-1 text-sm text-white/60">{MODE_INFO[mode].detail}</p>
            <div className="mt-5 flex flex-wrap gap-2">
              {ACTIONS[mode].map((a) => (
                <Link
                  key={a.href}
                  href={a.href}
                  className="rounded-xl bg-gold-400 px-4 py-2 font-display text-lg uppercase tracking-wider text-arena-950 hover:bg-gold-300"
                >
                  {a.label}
                </Link>
              ))}
            </div>
          </li>
        ))}
      </ul>
      <div className="mt-8 flex flex-wrap items-center justify-between gap-4 rounded-3xl border border-dashed border-gold-400/40 bg-gold-400/5 p-6">
        <div>
          <h2 className="font-display text-2xl uppercase tracking-wider">Got a room code?</h2>
          <p className="text-sm text-white/60">Join a Hybrid or Multiplayer room a friend created.</p>
        </div>
        <Link href="/rooms/join" className="rounded-xl border border-gold-400/60 px-4 py-2 font-display text-lg uppercase tracking-wider text-gold-300 hover:bg-gold-400/10">
          Join existing room
        </Link>
      </div>
    </div>
  );
}
