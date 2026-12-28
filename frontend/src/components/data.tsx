"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { Button, Spinner } from "@/components/ui";
import { clsx } from "@/components/ui/clsx";
import type { ApiError } from "@/lib/api/client";

export function PageHeader({ eyebrow, title, children }: { eyebrow: string; title: ReactNode; children?: ReactNode }) {
  return (
    <header className="mb-8">
      <p className="text-xs font-semibold uppercase tracking-[0.3em] text-gold-300">{eyebrow}</p>
      <h1 className="mt-2 font-display text-4xl uppercase tracking-tight sm:text-5xl">{title}</h1>
      {children && <div className="mt-3 max-w-3xl text-white/65">{children}</div>}
    </header>
  );
}

const TONES = {
  gold: "border-gold-400/40 bg-gold-400/10 text-gold-300",
  pitch: "border-pitch-400/40 bg-pitch-400/10 text-pitch-400",
  ember: "border-ember-500/40 bg-ember-500/10 text-orange-200",
  muted: "border-white/15 bg-white/5 text-white/70",
  sky: "border-sky-400/40 bg-sky-400/10 text-sky-300",
} as const;

export function Badge({ tone = "muted", children, title }: { tone?: keyof typeof TONES; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={clsx("inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wider", TONES[tone])}>
      {children}
    </span>
  );
}

export function VerificationBadge({ status }: { status: string }) {
  const tone = status === "verified" ? "pitch" : status === "conflicting" ? "ember" : "muted";
  const label = status === "verified" ? "Verified" : status === "unverified" ? "Partial record" : status;
  return (
    <Badge tone={tone} title={`Verification status: ${status}`}>
      {label}
    </Badge>
  );
}

export function OverseasBadge({ overseas }: { overseas: boolean | null }) {
  if (overseas === null) return <Badge title="Not published">Unknown</Badge>;
  return overseas ? <Badge tone="sky">Overseas</Badge> : <Badge>Indian</Badge>;
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <p role="status" className="flex items-center gap-3 py-10 text-white/60">
      <Spinner className="text-gold-400" /> {label}
    </p>
  );
}

export function ErrorState({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  return (
    <div role="alert" className="rounded-2xl border border-ember-500/40 bg-ember-500/10 p-6">
      <p className="font-display text-xl uppercase tracking-wider text-orange-200">
        {error.status === 404 ? "Not found" : "Could not load data"}
      </p>
      <p className="mt-1 text-sm text-orange-100/80">{error.message}</p>
      {onRetry && error.status !== 404 && (
        <Button variant="ghost" className="mt-4 px-4 py-2 text-sm" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-2xl border border-dashed border-white/15 p-10 text-center">
      <p className="font-display text-2xl uppercase tracking-wider text-white/80">{title}</p>
      {children && <p className="mt-2 text-sm text-white/50">{children}</p>}
    </div>
  );
}

export function StatTile({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="rounded-2xl border border-white/10 bg-arena-950/60 p-4">
      <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-white/45">{label}</p>
      <p className="mt-1 font-display text-3xl tracking-tight text-white">{value}</p>
      {hint && <p className="mt-1 text-xs text-white/50">{hint}</p>}
    </div>
  );
}

export function Pagination({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const to = Math.min(total, page * pageSize);
  return (
    <nav aria-label="Pagination" className="mt-4 flex flex-wrap items-center justify-between gap-3 text-sm text-white/60">
      <p>
        Showing <span className="text-white">{from}</span> to <span className="text-white">{to}</span> of{" "}
        <span className="text-white">{total}</span>
      </p>
      <div className="flex items-center gap-2">
        <Button variant="ghost" className="px-3 py-1.5 text-sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          Previous
        </Button>
        <span aria-current="page">
          Page {page} of {pages}
        </span>
        <Button variant="ghost" className="px-3 py-1.5 text-sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          Next
        </Button>
      </div>
    </nav>
  );
}

export function SelectFilter({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: [string, string][] }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.2em] text-white/50">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-xl border border-white/10 bg-arena-950/70 px-3 py-2.5 text-sm text-white outline-none focus:border-gold-400 focus:ring-2 focus:ring-gold-400/30"
      >
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </label>
  );
}

export function FranchiseChip({ code }: { code: string | null }) {
  if (!code) return <span className="text-white/40">—</span>;
  return (
    <Link
      href={`/franchises/${code}`}
      className="inline-flex min-w-12 justify-center rounded-lg border border-gold-400/30 bg-gold-400/10 px-2 py-0.5 font-display text-sm tracking-wider text-gold-300 hover:bg-gold-400/20"
    >
      {code}
    </Link>
  );
}

export function SourceNote({ title, url, date }: { title: string; url: string; date?: string | null }) {
  return (
    <p className="text-xs text-white/45">
      Source:{" "}
      <a href={url} target="_blank" rel="noopener noreferrer" className="text-white/70 underline decoration-white/30 underline-offset-2 hover:text-white">
        {title}
      </a>
      {date ? ` (published ${date})` : ""}
    </p>
  );
}
