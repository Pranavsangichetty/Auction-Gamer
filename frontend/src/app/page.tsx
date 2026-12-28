import Link from "next/link";

const SEATS = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10"];

export default function HomePage() {
  return (
    <div className="grid items-center gap-12 lg:grid-cols-[1.15fr_1fr]">
      <section>
        <p className="mb-4 inline-flex items-center gap-2 rounded-full border border-gold-400/30 bg-gold-400/10 px-3 py-1 text-xs font-semibold uppercase tracking-[0.25em] text-gold-300">
          <span className="size-1.5 rounded-full bg-pitch-400" aria-hidden /> IPL 2026 mini-auction season
        </p>
        <h1 className="font-display text-5xl uppercase leading-[0.95] tracking-tight sm:text-7xl">
          The gavel is <span className="gold-text">yours</span>
          <br />
          to command
        </h1>
        <p className="mt-6 max-w-xl text-lg text-white/70">
          Take a franchise seat at a ten-team auction table. Out-think rival owners and strategic AI
          franchises, protect your purse and build a squad that can win.
        </p>
        <div className="mt-8 flex flex-wrap gap-3">
          <Link
            href="/register"
            className="rounded-xl bg-gradient-to-b from-gold-400 to-gold-600 px-6 py-3 font-display text-xl uppercase tracking-wider text-arena-950 shadow-[0_8px_30px_-8px_rgb(248_205_92/0.6)]"
          >
            Claim a seat
          </Link>
          <Link
            href="/login"
            className="rounded-xl border border-white/15 bg-white/5 px-6 py-3 font-display text-xl uppercase tracking-wider hover:bg-white/10"
          >
            Sign in
          </Link>
        </div>
      </section>

      <section aria-label="Ten franchise seats" className="light-sweep relative overflow-hidden rounded-3xl border border-white/10 bg-arena-900/70 p-6 backdrop-blur">
        <div className="mb-5 flex items-center justify-between">
          <p className="font-display text-lg uppercase tracking-widest text-white/60">Auction floor</p>
          <p className="font-display text-lg uppercase tracking-widest text-gold-300">10 seats</p>
        </div>
        <ul className="grid grid-cols-5 gap-3">
          {SEATS.map((seat, i) => (
            <li
              key={seat}
              className={`grid aspect-[3/4] place-items-center rounded-xl border font-display text-2xl ${
                i === 0
                  ? "border-gold-400 bg-gold-400/15 text-gold-300 shadow-[0_0_30px_-6px_rgb(248_205_92/0.7)]"
                  : "border-white/10 bg-arena-800/60 text-white/50"
              }`}
            >
              {seat}
            </li>
          ))}
        </ul>
        <div className="mt-6 grid grid-cols-3 gap-3 text-center">
          {[
            ["Solo", "1 human + 9 AI"],
            ["Hybrid", "2 to 9 humans"],
            ["Multiplayer", "10 humans"],
          ].map(([mode, detail]) => (
            <div key={mode} className="rounded-xl border border-white/10 bg-arena-950/50 p-3">
              <p className="font-display text-lg uppercase tracking-wider">{mode}</p>
              <p className="text-xs text-white/50">{detail}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
