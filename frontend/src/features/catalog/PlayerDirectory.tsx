"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import {
  Badge,
  EmptyState,
  ErrorState,
  FranchiseChip,
  Loading,
  OverseasBadge,
  PageHeader,
  Pagination,
  SelectFilter,
} from "@/components/data";
import { TextField } from "@/components/ui";
import type { Page, PlayerSummary } from "@/lib/api/catalog-types";
import { useApi } from "@/lib/api/useApi";
import { ACQUISITION_LABEL, ROLE_LABEL, capitalise, formatInrShort } from "@/lib/format";

const FRANCHISES = ["CSK", "DC", "GT", "KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH"];
const PAGE_SIZE = 25;
const FILTER_KEYS = ["q", "role", "overseas", "capped", "franchise", "pool", "outcome", "sort"] as const;

export function PlayerDirectory() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [search, setSearch] = useState(params.get("q") ?? "");
  const page = Math.max(1, Number(params.get("page") ?? "1") || 1);

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params.toString());
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    if (!("page" in changes)) next.delete("page");
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  }

  // Debounce free-text search so typing does not fire a request per keystroke.
  useEffect(() => {
    const current = params.get("q") ?? "";
    if (search === current) return;
    const id = setTimeout(() => update({ q: search.trim() }), 300);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  const query = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE), season: "2026" });
  for (const key of FILTER_KEYS) {
    const value = params.get(key);
    if (value) query.set(key, value);
  }
  const { data, error, loading, reload } = useApi<Page<PlayerSummary>>(`/players?${query.toString()}`);
  const value = (key: string) => params.get(key) ?? "";
  const anyFilter = FILTER_KEYS.some((k) => params.get(k));

  return (
    <div>
      <PageHeader eyebrow="IPL 2026 player pool" title={<>Player <span className="gold-text">directory</span></>}>
        Every player in an official 2026 squad, auction list or release list. Details come only from official
        records; anything not published is shown as missing rather than guessed.
      </PageHeader>

      <form role="search" onSubmit={(e) => e.preventDefault()} className="mb-6 grid gap-3 rounded-3xl border border-white/10 bg-arena-900/70 p-4 sm:grid-cols-2 lg:grid-cols-4">
        <TextField label="Search players" type="search" placeholder="Name" value={search} onChange={(e) => setSearch(e.target.value)} className="sm:col-span-2" />
        <SelectFilter label="Group" value={value("pool")} onChange={(v) => update({ pool: v })} options={[["", "All 2026 players"], ["squad", "In a 2026 squad"], ["auction", "Auction list"], ["released", "Released"]]} />
        <SelectFilter label="Role" value={value("role")} onChange={(v) => update({ role: v })} options={[["", "Any role"], ...Object.entries(ROLE_LABEL)]} />
        <SelectFilter label="Nationality" value={value("overseas")} onChange={(v) => update({ overseas: v })} options={[["", "Indian and overseas"], ["false", "Indian"], ["true", "Overseas"]]} />
        <SelectFilter label="Capped status" value={value("capped")} onChange={(v) => update({ capped: v })} options={[["", "Any"], ["CAPPED", "Capped"], ["UNCAPPED", "Uncapped"], ["ASSOCIATE", "Associate"]]} />
        <SelectFilter label="Franchise" value={value("franchise")} onChange={(v) => update({ franchise: v })} options={[["", "Any franchise"], ...FRANCHISES.map((c) => [c, c] as [string, string])]} />
        <SelectFilter label="Auction outcome" value={value("outcome")} onChange={(v) => update({ outcome: v })} options={[["", "Any"], ["SOLD", "Sold"], ["UNSOLD", "Unsold"]]} />
        <SelectFilter label="Sort" value={value("sort")} onChange={(v) => update({ sort: v })} options={[["", "Name"], ["price_desc", "Highest auction price"], ["reserve_desc", "Highest reserve price"]]} />
        {anyFilter && (
          <button
            type="button"
            onClick={() => {
              setSearch("");
              router.replace(pathname, { scroll: false });
            }}
            className="self-end rounded-xl px-3 py-2.5 text-left text-sm font-semibold uppercase tracking-widest text-gold-300 hover:text-gold-400"
          >
            Clear filters
          </button>
        )}
      </form>

      {loading && !data && <Loading label="Loading players" />}
      {error && <ErrorState error={error} onRetry={reload} />}
      {data && data.items.length === 0 && <EmptyState title="No players match">Try removing a filter or searching another name.</EmptyState>}
      {data && data.items.length > 0 && (
        <div aria-busy={loading} className={loading ? "opacity-60 transition" : "transition"}>
          <div className="overflow-x-auto rounded-3xl border border-white/10 bg-arena-900/70">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="border-b border-white/10 text-[11px] uppercase tracking-[0.2em] text-white/45">
                <tr>
                  <th className="px-4 py-3 font-semibold">Player</th>
                  <th className="px-4 py-3 font-semibold">Role</th>
                  <th className="px-4 py-3 font-semibold">Status</th>
                  <th className="px-4 py-3 font-semibold">Franchise</th>
                  <th className="px-4 py-3 font-semibold">2026 auction</th>
                  <th className="px-4 py-3 text-right font-semibold">Price</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {data.items.map((p) => (
                  <tr key={p.id} className="hover:bg-white/[0.03]">
                    <td className="px-4 py-3">
                      <Link href={`/players/${p.id}`} className="font-medium text-white hover:text-gold-300">
                        {p.full_name}
                      </Link>
                      <p className="text-xs text-white/45">{p.country ?? "Country not published"}</p>
                    </td>
                    <td className="px-4 py-3 text-white/70">{p.primary_role ? ROLE_LABEL[p.primary_role] : <span className="text-white/35">—</span>}</td>
                    <td className="px-4 py-3">
                      <span className="flex flex-wrap gap-1.5">
                        <OverseasBadge overseas={p.is_overseas} />
                        {p.capped_status && <Badge>{capitalise(p.capped_status)}</Badge>}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span className="flex items-center gap-2">
                        <FranchiseChip code={p.franchise_code} />
                        {p.acquisition_type && <span className="text-xs text-white/45">{ACQUISITION_LABEL[p.acquisition_type]}</span>}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      {p.auction_outcome === "SOLD" && <Badge tone="pitch">Sold</Badge>}
                      {p.auction_outcome === "UNSOLD" && <Badge tone="ember">Unsold</Badge>}
                      {!p.auction_outcome && <span className="text-white/35">Not entered</span>}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <span className="font-display text-base tracking-wide text-gold-300">{formatInrShort(p.final_price_paise)}</span>
                      {p.reserve_price_paise !== null && <p className="text-xs text-white/40">Reserve {formatInrShort(p.reserve_price_paise)}</p>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={(p) => update({ page: String(p) })} />
        </div>
      )}
    </div>
  );
}
